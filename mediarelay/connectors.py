import base64
import hashlib
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import PurePosixPath
from typing import Protocol
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

import httpx

CHUNK = 256 * 1024
VARIABLE = re.compile(r"\{([a-z_]+)\}")


class TransferError(Exception):
    def __init__(self, code, retryable=True):
        self.code = code
        self.retryable = retryable
        super().__init__(code)


class Connector(Protocol):
    def upload(self, asset, file, target) -> str: ...


def endpoint(value, *, allow_http=False):
    parsed = urlsplit(value)
    schemes = {"https", "http"} if allow_http else {"https"}
    if (
        parsed.scheme not in schemes
        or not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "use an HTTPS endpoint without embedded credentials or query parameters"
        )
    _ = parsed.port
    return value.rstrip("/")


def remote_path(template, asset):
    date = datetime.fromisoformat(asset["imported_at"])
    metadata = asset.get("metadata", {})
    substitutions = {
        "year": f"{date.year:04}",
        "month": f"{date.month:02}",
        "day": f"{date.day:02}",
        "date": date.date().isoformat(),
        "import_date": date.date().isoformat(),
        "capture_date": metadata.get("capture_date", date.date().isoformat()),
        "camera_model": metadata.get("camera_model", "unknown-camera"),
        "camera_serial": metadata.get("camera_serial", "unknown-serial"),
        "device_id": asset.get("device_id", "edge"),
        "original_filename": asset["name"],
        "extension": PurePosixPath(asset["name"]).suffix.lstrip("."),
        "checksum": asset["sha256"],
        "source": asset["source"],
    }

    def replace(match):
        if match[1] not in substitutions:
            raise ValueError("unknown template variable")
        return re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", substitutions[match[1]])

    expanded = VARIABLE.sub(replace, template.strip("/"))
    parts = expanded.split("/")
    if (
        not all(parts)
        or any(part in {".", ".."} or len(part.encode()) > 255 for part in parts)
        or any(character in expanded for character in "{}\\")
        or len(expanded.encode()) > 1024
    ):
        raise ValueError("invalid destination path")
    return "/".join(quote(part, safe="") for part in parts)


def check(response, accepted):
    status = response.status_code
    if status in accepted:
        return
    if status in {401, 403}:
        raise TransferError("destination_auth", False)
    if status in {400, 405, 412, 413, 415, 422}:
        raise TransferError(f"destination_http_{status}", False)
    raise TransferError(f"destination_http_{status}")


def verify_download(client, url, asset):
    with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
        check(response, {200})
        total = 0
        checksum = hashlib.sha256()
        for chunk in response.iter_bytes(CHUNK):
            total += len(chunk)
            if total > asset["size"]:
                raise TransferError("remote_conflict", False)
            checksum.update(chunk)
        if total != asset["size"] or checksum.hexdigest() != asset["sha256"]:
            raise TransferError("remote_conflict", False)


class WebDAV:
    def __init__(self, config, client):
        self.client = client
        self.url = config.url.rstrip("/")
        self.mode = config.mode
        self.processing_timeout = min(config.timeout_seconds, 30)

    def after_processing(self, operation):
        deadline = time.monotonic() + self.processing_timeout
        interval = 0.25
        while True:
            try:
                return operation()
            except TransferError as error:
                remaining = deadline - time.monotonic()
                if error.code != "destination_http_425" or remaining <= 0:
                    raise
                time.sleep(min(interval, remaining))
                interval = min(interval * 2, 4)

    def _verify(self, url, asset):
        verify_download(self.client, url, asset)

    def move(self, staged, final):
        response = self.client.request(
            "MOVE", staged, headers={"Destination": final, "Overwrite": "F"}
        )
        check(response, {201, 204, 412})
        return response.status_code

    def upload(self, asset, file, target):
        url = self.url
        segments = target.split("/")
        for segment in segments[:-1]:
            url += "/" + segment
            response = self.client.request("MKCOL", url)
            check(response, {200, 201, 204, 405})
        final = url + "/" + segments[-1]
        staged = url + "/.mediarelay-" + uuid4().hex + ".part"
        moved = False
        try:
            with file.open("rb") as stream:
                response = self.client.put(
                    staged,
                    content=iter(lambda: stream.read(CHUNK), b""),
                    headers={
                        "If-None-Match": "*",
                        "Content-Length": str(asset["size"]),
                        "Content-Type": "application/octet-stream",
                    },
                )
            check(response, {200, 201, 204})
            status = self.after_processing(lambda: self.move(staged, final))
            moved = status != 412
            if not moved and self.mode != "PUSH_WITH_VERIFICATION":
                raise TransferError("destination_http_412", False)
            if self.mode == "PUSH_WITH_VERIFICATION":
                self.after_processing(lambda: self._verify(final, asset))
            return target
        finally:
            if not moved:
                # The staging name is unique to this attempt and never denotes the destination object.
                try:
                    self.client.delete(staged)
                except httpx.RequestError:
                    pass


class Immich:
    def __init__(self, config, client):
        self.client = client
        self.url = config.url.rstrip("/")
        self.mode = config.mode

    def upload(self, asset, file, target):
        with file.open("rb") as stream:
            response = self.client.post(
                self.url + "/assets",
                headers={"x-immich-checksum": asset["sha1"]},
                data={
                    "deviceAssetId": asset["sha256"],
                    "deviceId": asset["device_id"],
                    "fileCreatedAt": asset["imported_at"],
                    "fileModifiedAt": asset["imported_at"],
                },
                files={
                    "assetData": (asset["name"], stream, "application/octet-stream")
                },
            )
        check(response, {200, 201})
        remote = response.json()["id"]
        if not re.fullmatch(r"[a-fA-F0-9-]{36}", remote):
            raise TransferError("invalid_remote_reference", False)
        if self.mode == "PUSH_WITH_VERIFICATION":
            metadata = self.client.get(self.url + "/assets/" + remote)
            check(metadata, {200})
            expected = base64.b64encode(bytes.fromhex(asset["sha1"])).decode()
            if metadata.json().get("checksum") != expected:
                raise TransferError("remote_conflict", False)
        return remote


CONNECTORS = {"opencloud": WebDAV, "webdav": WebDAV, "immich": Immich}


def upload(config, asset, file, target, *, checkpoint=None):
    if config.kind == "s3":
        from .s3 import upload_s3

        return upload_s3(config, asset, file, target, checkpoint=checkpoint)
    with destination_client(config) as client:
        return CONNECTORS[config.kind](config, client).upload(asset, file, target)


@contextmanager
def destination_client(config):
    secret = config.secret.get_secret_value()
    headers = {"x-api-key": secret} if config.kind == "immich" else {}
    auth = (
        (config.username, secret)
        if config.username and config.kind != "immich"
        else None
    )
    if not auth and config.kind != "immich":
        headers["Authorization"] = "Bearer " + secret
    try:
        with httpx.Client(
            timeout=config.timeout_seconds,
            headers=headers,
            auth=auth,
            trust_env=False,
        ) as client:
            yield client
    except httpx.RequestError as exc:
        raise TransferError("destination_unavailable") from exc
    except (ValueError, KeyError) as exc:
        raise TransferError("invalid_destination_response") from exc


def verify_remote(config, asset, target, reference):
    if config.kind == "s3":
        from .s3 import verify_s3

        if reference != unquote(target):
            raise TransferError("invalid_remote_reference", False)
        verify_s3(config, asset, reference)
        return
    with destination_client(config) as client:
        if config.kind == "immich":
            if not re.fullmatch(r"[a-fA-F0-9-]{36}", reference):
                raise TransferError("invalid_remote_reference", False)
            url = config.url.rstrip("/") + "/assets/" + reference + "/original"
            verify_download(client, url, asset)
        else:
            if reference != target:
                raise TransferError("invalid_remote_reference", False)
            path = reference.split("/")
            if not all(path) or any(
                unquote(part) in {".", ".."} or quote(unquote(part), safe="") != part
                for part in path
            ):
                raise TransferError("invalid_remote_reference", False)
            adapter = WebDAV(config, client)
            adapter.after_processing(
                lambda: adapter._verify(adapter.url + "/" + reference, asset)
            )
