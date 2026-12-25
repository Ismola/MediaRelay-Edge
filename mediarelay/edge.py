import asyncio
import fcntl
import hmac
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from prometheus_client import Counter
from pydantic import Field, SecretStr, ValidationError
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from . import __version__
from .catalog import Catalog, MultipartCheckpoint, MultipartStopped, StorageFull
from .connectors import TransferError, endpoint, remote_path, upload
from .contracts import (
    Checksum,
    Contract,
    DeviceActivity,
    DevicePolicy,
    DeviceSettings,
    EdgeConfig,
    HotspotMode,
    Identifier,
    Policy,
    Rule,
    Telemetry,
)
from .hardware import inventory
from .media import IMAGE_EXTENSIONS, PREVIEW_LOCK, thumbnail
from .originals import OriginalError, list_originals, remove_original
from .rules import Decision, decisions
from .sources import discover_ptp, mounted_usb, scan_camera, scan_folders
from .web import application, bearer, private_write, token

LOG = logging.getLogger(__name__)
DEFAULT_SERVER_URL = "https://mediarelay.ismola.dev"
TRANSFERS = Counter("mediarelay_transfers", "Transfer attempts", ["result"])
DUMMY = {
    "imported_at": "2026-01-01T00:00:00+00:00",
    "name": "example.jpg",
    "sha256": "a" * 64,
    "source": "card",
}
HEX = re.compile(r"[0-9a-f]{64}")


def serialized(config, *, secrets=False):
    result = config.model_dump(mode="json", exclude_defaults=secrets)
    for item, original in zip(
        result.get("destinations", []), config.destinations, strict=True
    ):
        item["secret"] = original.secret.get_secret_value() if secrets else ""
    return result


def destination_identity(destination):
    return json.dumps(
        [
            destination.kind,
            destination.url.rstrip("/"),
            destination.bucket,
            destination.region,
        ]
    )


class Relay:
    def __init__(self, path):
        self.path = path
        self.default_server_url = endpoint(
            os.environ.get("MEDIARELAY_DEFAULT_SERVER_URL") or DEFAULT_SERVER_URL
        )
        self.stop = threading.Event()
        self.scan = threading.Event()
        self.lock = threading.RLock()
        self.source_lock = threading.Lock()
        self.catalog = Catalog(path)
        key_path = path / "access-token"
        if not key_path.exists():
            private_write(key_path, token() + "\n")
        self.access = key_path.read_text().strip()
        self.id = self.catalog.get("id")
        if not self.id:
            import uuid

            self.id = uuid.uuid4().hex
            self.catalog.set("id", self.id)
        if (
            os.environ.get("MEDIARELAY_AUTO_PAIR") == "1"
            and self.catalog.get("connection") is None
        ):
            name = os.environ.get("MEDIARELAY_DEVICE_NAME") or platform.node()
            self.catalog.set(
                "connection",
                json.dumps(
                    {
                        "url": self.default_server_url,
                        "name": name[:64] or "MediaRelay Edge",
                        "proof": token(),
                    }
                ),
            )
        self.folders = {
            f"folder-{index}": Path(item)
            for index, item in enumerate(
                os.environ.get("MEDIARELAY_SOURCES", "/sources").split(":")
            )
            if item
        }
        self.cameras = 0
        self.scan_error = None
        self.server_connected = False
        self.observed_network = {}
        self.management_scan = None
        if self.catalog.get("management_revision") is None:
            self.catalog.set("management_revision", token())
        with self.catalog.connect() as db:
            db.executemany(
                "INSERT OR IGNORE INTO destination_identity VALUES (?,?)",
                [
                    (item.id, destination_identity(item))
                    for item in self.config().destinations
                ],
            )
            # Old catalogs may contain jobs for a destination removed before identities were stored.
            db.execute(
                "INSERT OR IGNORE INTO destination_identity SELECT DISTINCT destination, '' FROM job"
            )

    def config(self):
        value = self.catalog.get("config")
        if value is not None:
            return EdgeConfig.model_validate_json(value)
        initial = os.environ.get("MEDIARELAY_CONFIG")
        if initial:
            return EdgeConfig.model_validate_json(Path(initial).read_text())
        return EdgeConfig(enable_ptp=os.environ.get("MEDIARELAY_PTP") == "1")

    def save(self, config, local, apply_existing):
        with self.catalog.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for destination in config.destinations:
                identity = destination_identity(destination)
                previous = db.execute(
                    "SELECT endpoint FROM destination_identity WHERE id=?",
                    (destination.id,),
                ).fetchone()
                if previous is not None and previous["endpoint"] != identity:
                    raise ValueError("Use a new destination ID when changing endpoint")
                db.execute(
                    "INSERT OR IGNORE INTO destination_identity VALUES (?,?)",
                    (destination.id, identity),
                )
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES ('config',?)",
                (json.dumps(serialized(config, secrets=True)),),
            )
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES ('management_revision',?)",
                (token(),),
            )
            if local:
                db.execute(
                    "INSERT OR REPLACE INTO settings VALUES ('local_changes','1')"
                )
            if apply_existing:
                for asset in db.execute("SELECT * FROM asset ORDER BY sha256"):
                    self.catalog.enqueue_rules(
                        db,
                        {**self.catalog.with_metadata(db, asset), "device_id": self.id},
                        config,
                    )
        self.scan.set()

    def queue(self):
        with self.catalog.connect() as db:
            return {
                row[0]: row[1]
                for row in db.execute("SELECT status,count(*) FROM job GROUP BY status")
            }

    def import_loop(self):
        last = 0
        while not self.stop.is_set():
            force = self.scan.wait(2)
            self.scan.clear()
            config = self.config()
            if not force and time.monotonic() - last < config.policy.poll_seconds:
                continue
            last = time.monotonic()
            ports = discover_ptp() if config.enable_ptp else []
            self.cameras = len(ports)
            if not force and not config.policy.automatic_import:
                continue
            try:
                with self.source_lock:
                    scan_folders(self, config)
                    camera_failed = False
                    for port in ports:
                        if not self.stop.is_set() and not scan_camera(
                            port, self, config, force
                        ):
                            camera_failed = True
                self.scan_error = "camera_unavailable" if camera_failed else None
            except StorageFull as exc:
                self.scan_error = exc.code
            except (OSError, ValueError):
                self.scan_error = "source_unavailable"
                LOG.warning("import_failed")

    def destination_for(self, identifier):
        destination = next(
            (entry for entry in self.config().destinations if entry.id == identifier),
            None,
        )
        if destination is None:
            raise TransferError("destination_removed", False)
        with self.catalog.connect() as db:
            identity = db.execute(
                "SELECT endpoint FROM destination_identity WHERE id=?", (identifier,)
            ).fetchone()
        if identity is None or identity["endpoint"] != destination_identity(
            destination
        ):
            raise TransferError("destination_changed", False)
        return destination

    def clean_cancelled_upload(self):
        with self.catalog.connect() as db:
            row = db.execute(
                """SELECT job.id,destination,target,upload_id FROM job JOIN multipart_upload
                ON multipart_upload.job_id=job.id WHERE status='CANCELLED' AND next_at<=?
                ORDER BY next_at,job.id LIMIT 1""",
                (time.time(),),
            ).fetchone()
            if row is None:
                return
            db.execute(
                "UPDATE job SET next_at=? WHERE id=?", (time.time() + 300, row["id"])
            )
        from .s3 import abort_s3

        try:
            abort_s3(
                self.destination_for(row["destination"]),
                row["target"],
                row["upload_id"],
            )
        except TransferError as exc:
            LOG.warning(
                "multipart_cleanup_deferred",
                extra={"job_id": row["id"], "error": exc.code},
            )
        else:
            with self.catalog.connect() as db:
                db.execute("DELETE FROM multipart_upload WHERE job_id=?", (row["id"],))
                db.execute("UPDATE job SET error=NULL WHERE id=?", (row["id"],))

    def transfer_loop(self):
        while not self.stop.is_set():
            item = self.catalog.claim()
            if not item:
                self.clean_cancelled_upload()
                self.stop.wait(2)
                continue
            job, asset = item
            asset["device_id"] = self.id
            try:
                destination = self.destination_for(job["destination"])
                if not job["target"]:
                    raise TransferError("invalid_destination_path", False)
                file = self.catalog.asset_file(asset["sha256"])
                if not file.is_file() or file.stat().st_size != asset["size"]:
                    raise TransferError("local_asset_missing", False)
                reference = upload(
                    destination,
                    asset,
                    file,
                    job["target"],
                    checkpoint=MultipartCheckpoint(self.catalog, job["id"])
                    if destination.kind == "s3"
                    else None,
                )
            except MultipartStopped:
                continue
            except (TransferError, OSError) as exc:
                error = (
                    exc if isinstance(exc, TransferError) else TransferError("local_io")
                )
                self.catalog.finish(job, error=error)
                TRANSFERS.labels(error.code).inc()
            else:
                self.catalog.finish(job, reference=reference)
                TRANSFERS.labels("completed").inc()

    def report(self, extended=False, include_hardware=False):
        config = self.config()
        queue = self.queue()
        storage = shutil.disk_usage(self.path)
        network = self.observed_network
        return Telemetry(
            version=__version__,
            revision=int(self.catalog.get("policy_revision", "0")),
            local_changes=self.catalog.get("local_changes") == "1",
            policy=config.policy,
            queue=sum(
                n
                for state, n in queue.items()
                if state not in {"COMPLETED", "CANCELLED"}
            ),
            cameras=self.cameras,
            free_bytes=storage.free,
            settings=DeviceSettings(
                enable_ptp=config.enable_ptp,
                storage_quota_mib=config.storage_quota_mib,
                hotspot_mode=config.hotspot_mode or network.get("hotspot_mode"),
            )
            if extended
            else None,
            activity=DeviceActivity(
                transferring=queue.get("UPLOADING", 0),
                waiting=queue.get("QUEUED", 0) + queue.get("RETRY_SCHEDULED", 0),
                paused=queue.get("PAUSED", 0),
                failed=queue.get("FAILED", 0),
                completed=queue.get("COMPLETED", 0),
                storage_total=storage.total,
                hotspot_mode=network.get("hotspot_mode"),
                hotspot_active=network.get("hotspot_active"),
                internet=network.get("internet"),
            )
            if extended
            else None,
            hardware=inventory() if include_hardware else None,
        )

    def apply_report(self, response, report, connection):
        with self.lock:
            current = self.report(extended=report.settings is not None)
            if (
                self.catalog.get("connection") != connection
                or current.policy != report.policy
                or current.settings != report.settings
                or current.local_changes != report.local_changes
            ):
                return
            revision = response.get("revision")
            if response.get("conflict"):
                self.catalog.set("config_conflict", "1")
            elif isinstance(revision, int) and revision >= int(
                self.catalog.get("policy_revision", "0")
            ):
                policy = DevicePolicy.model_validate(response["policy"])
                with self.catalog.connect() as db:
                    config = self.config()
                    updated = config.model_copy(
                        update={
                            "policy": Policy.model_validate(
                                policy.model_dump(exclude={"edge"})
                            ),
                            **(
                                policy.edge.model_dump(exclude_none=True)
                                if policy.edge
                                else {}
                            ),
                        }
                    )
                    if updated != config:
                        db.execute(
                            "INSERT OR REPLACE INTO settings VALUES ('config',?)",
                            (json.dumps(serialized(updated, secrets=True)),),
                        )
                        db.execute(
                            "INSERT OR REPLACE INTO settings VALUES ('management_revision',?)",
                            (token(),),
                        )
                    db.executemany(
                        "INSERT OR REPLACE INTO settings VALUES (?,?)",
                        [
                            ("policy_revision", str(revision)),
                            ("local_changes", "0"),
                            ("config_conflict", "0"),
                        ],
                    )
                if (
                    updated.enable_ptp != config.enable_ptp
                    or updated.policy != config.policy
                ):
                    self.scan.set()

    async def sync_network(self):
        while True:
            try:
                status = await asyncio.to_thread(network_request, "GET", "/status")
                self.observed_network = status
                desired = self.config().hotspot_mode
                if (
                    desired
                    and "hotspot_mode" in status
                    and status["hotspot_mode"] != desired
                ):
                    await asyncio.to_thread(
                        network_request, "POST", "/policy", {"mode": desired}
                    )
            except HTTPException:
                self.observed_network = {}
            await asyncio.sleep(4)

    async def sync(self):
        agent = "MediaRelay-Edge/" + __version__
        async with httpx.AsyncClient(
            timeout=12, trust_env=False, headers={"User-Agent": agent}
        ) as client:
            delay = 2
            last_code = None
            while True:
                connection = self.catalog.get("connection")
                if connection and connection != "{}":
                    settings = json.loads(connection)
                    url, proof = settings["url"], settings["proof"]
                    try:
                        if not settings.get("paired"):
                            state = await client.post(
                                url + "/api/v1/pair",
                                json={
                                    "device_id": self.id,
                                    "name": settings["name"],
                                    "proof": proof,
                                },
                            )
                            state.raise_for_status()
                            payload = state.json()
                            settings.update(payload)
                            with self.lock:
                                if self.catalog.get("connection") == connection:
                                    self.catalog.set("connection", json.dumps(settings))
                                    code = payload.get("code")
                                    if (
                                        isinstance(code, str)
                                        and re.fullmatch(r"[a-f0-9]{16}", code)
                                        and code != last_code
                                    ):
                                        LOG.info("Código de vinculación: %s", code)
                                    last_code = code
                        else:
                            info = await client.get(url + "/api/v1/info")
                            info.raise_for_status()
                            capabilities = info.json()
                            extended = capabilities.get("device_settings") == 1
                            include_hardware = (
                                capabilities.get("hardware_inventory") == 1
                            )
                            websocket = (
                                url.replace("https://", "wss://", 1)
                                + "/api/v1/device/events"
                            )
                            async with connect(
                                websocket,
                                additional_headers={"Authorization": "Bearer " + proof},
                                open_timeout=10,
                                close_timeout=2,
                                max_size=32_768,
                                user_agent_header=agent,
                                proxy=None,
                            ) as stream:
                                while self.catalog.get("connection") == connection:
                                    report = self.report(extended, include_hardware)
                                    await stream.send(
                                        report.model_dump_json(exclude_none=True)
                                    )
                                    state = json.loads(
                                        await asyncio.wait_for(stream.recv(), 12)
                                    )
                                    self.server_connected = True
                                    self.apply_report(state, report, connection)
                                    if capabilities.get("remote_management") == 1:
                                        await self.sync_management(
                                            client, url, proof, connection
                                        )
                                    for command in state.get("commands", []):
                                        if datetime.fromisoformat(
                                            command["expires_at"]
                                        ) > datetime.now(UTC):
                                            if command["action"] == "camera.scan":
                                                self.scan.set()
                                            elif command["action"] == "sync.retry":
                                                with self.catalog.connect() as db:
                                                    db.execute(
                                                        "UPDATE job SET status='QUEUED',next_at=0 "
                                                        "WHERE target<>'' AND status IN ('FAILED','RETRY_SCHEDULED')"
                                                    )
                                            await stream.send(
                                                json.dumps({"completed": command["id"]})
                                            )
                                    delay = 2
                                    await asyncio.sleep(15)
                        delay = 2
                    except (
                        httpx.HTTPError,
                        WebSocketException,
                        OSError,
                        ValueError,
                        TimeoutError,
                        KeyError,
                    ):
                        self.server_connected = False
                        delay = min(60, delay * 2)
                else:
                    self.server_connected = False
                await asyncio.sleep(delay)

    async def sync_management(self, client, url, proof, connection):
        try:
            snapshot = await asyncio.to_thread(management_snapshot, self)
            receipt = json.loads(self.catalog.get("management_receipt", "null"))
            response = await client.post(
                url + "/api/v1/device/management",
                headers={"Authorization": "Bearer " + proof},
                json={"snapshot": snapshot, "receipt": receipt},
            )
            response.raise_for_status()
            change = response.json().get("change")
            if change and (not receipt or change.get("id") != receipt["id"]):
                await asyncio.to_thread(apply_management, self, connection, change)
        except (httpx.HTTPError, ValueError, OSError):
            LOG.debug("remote_management_unavailable")


@asynccontextmanager
async def lifespan(app):
    path = Path(os.environ.get("MEDIARELAY_STATE", "state"))
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path / ".lock").open("a") as exclusive:
        fcntl.flock(exclusive, fcntl.LOCK_EX | fcntl.LOCK_NB)
        relay = Relay(path)
        app.state.relay = relay
        workers = [
            threading.Thread(target=target, daemon=True)
            for target in (relay.import_loop, relay.transfer_loop)
        ]
        for worker in workers:
            worker.start()
        connection = asyncio.create_task(relay.sync())
        network = asyncio.create_task(relay.sync_network())
        try:
            yield
        finally:
            relay.stop.set()
            connection.cancel()
            network.cancel()
            await asyncio.gather(connection, network, return_exceptions=True)


def edge_stats(request):
    relay = request.app.state.relay
    queue = relay.queue()
    return [
        ("mediarelay_edge_cameras", "Detected cameras", relay.cameras),
        (
            "mediarelay_edge_storage_free_bytes",
            "Available storage",
            shutil.disk_usage(relay.path).free,
        ),
        (
            "mediarelay_edge_queue",
            "Jobs awaiting transfer",
            sum(
                queue.get(state, 0)
                for state in ("QUEUED", "RETRY_SCHEDULED", "PAUSED", "UPLOADING")
            ),
        ),
    ]


app = application("Edge", lifespan, edge_stats)


def authenticated(request: Request):
    relay = request.app.state.relay
    if not hmac.compare_digest(bearer(request), relay.access):
        raise HTTPException(401, "Invalid access key")
    return relay


@app.get("/readyz")
def ready(request: Request):
    request.app.state.relay.catalog.get("id")
    return {"status": "ready"}


@app.get("/api/v1/status")
def status(relay=Depends(authenticated)):
    connection = json.loads(relay.catalog.get("connection", "{}"))
    return {
        "device": relay.id,
        "version": __version__,
        "cameras": relay.cameras,
        "hardware": inventory(),
        "queue": relay.queue(),
        "storage_free": shutil.disk_usage(relay.path).free,
        "sources": list(relay.folders)
        + [source for root in relay.folders.values() for source in mounted_usb(root)],
        "import_error": relay.scan_error,
        "pairing": {
            key: connection.get(key)
            for key in ("url", "name", "code", "paired", "expires_at")
        },
        "default_server_url": relay.default_server_url,
        "config_conflict": relay.catalog.get("config_conflict") == "1",
        "server_connected": relay.server_connected,
    }


@app.post("/api/v1/import")
def start_import(relay=Depends(authenticated)):
    relay.scan.set()
    return {"status": "scheduled"}


@app.get("/api/v1/assets")
def assets(
    offset: int = Query(0, ge=0, le=2**31 - 1),
    limit: int = Query(100, ge=1, le=100),
    source: Identifier | None = None,
    extension: str | None = Query(None, pattern=r"^[a-zA-Z0-9]{1,12}$"),
    relay=Depends(authenticated),
):
    filters = []
    parameters = []
    if source:
        filters.append("source=?")
        parameters.append(source)
    if extension:
        filters.append("lower(name) LIKE ?")
        parameters.append("%." + extension.lower())
    where = (" WHERE " + " AND ".join(filters)) if filters else ""
    with relay.catalog.connect() as db:
        return [
            relay.catalog.with_metadata(db, row)
            for row in db.execute(
                "SELECT sha256,size,name,source,imported_at FROM asset"
                + where
                + " ORDER BY imported_at DESC,sha256 LIMIT ? OFFSET ?",
                (*parameters, limit, offset),
            )
        ]


@app.get("/api/v1/assets/{checksum}")
def download(checksum: str, relay=Depends(authenticated)):
    if not HEX.fullmatch(checksum):
        raise HTTPException(404)
    with relay.catalog.connect() as db:
        row = db.execute(
            "SELECT name FROM asset WHERE sha256=?", (checksum,)
        ).fetchone()
    file = relay.catalog.asset_file(checksum)
    if row is None or not file.is_file():
        raise HTTPException(404)
    return FileResponse(
        file, filename=row["name"], media_type="application/octet-stream"
    )


@app.get("/api/v1/assets/{checksum}/thumbnail")
def asset_preview(checksum: Checksum, relay=Depends(authenticated)):
    try:
        from PIL import Image
    except ModuleNotFoundError as error:
        raise HTTPException(503, "Preview support unavailable") from error

    with relay.catalog.connect() as db:
        row = db.execute(
            "SELECT name,size FROM asset WHERE sha256=?", (checksum,)
        ).fetchone()
    if row is None or row["name"].rsplit(".", 1)[-1].lower() not in IMAGE_EXTENSIONS:
        raise HTTPException(404, "Preview unavailable")
    if row["size"] > 64 * 1024**2:
        raise HTTPException(422, "Image too large to preview")
    if not PREVIEW_LOCK.acquire(blocking=False):
        raise HTTPException(429, "Another preview is rendering")
    try:
        content = thumbnail(relay.catalog.asset_file(checksum))
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise HTTPException(422, "Preview unavailable") from error
    finally:
        PREVIEW_LOCK.release()
    return Response(content, media_type="image/jpeg")


@app.get("/api/v1/jobs")
def jobs(
    offset: int = Query(0, ge=0, le=2**31 - 1),
    asset: Checksum | None = None,
    relay=Depends(authenticated),
):
    where, parameters = (" WHERE sha256=?", (asset,)) if asset else ("", ())
    with relay.catalog.connect() as db:
        return [
            dict(row)
            for row in db.execute(
                """SELECT id,sha256,destination,status,error,attempts,
                EXISTS (SELECT 1 FROM multipart_upload WHERE job_id=job.id AND phase='uploading')
                AS multipart_active FROM job"""
                + where
                + " ORDER BY id DESC LIMIT 100 OFFSET ?",
                (*parameters, offset),
            )
        ]


@app.get("/api/v1/assets/{checksum}/originals")
def originals(checksum: Checksum, relay=Depends(authenticated)):
    try:
        return {"originals": list_originals(relay, checksum)}
    except OriginalError as error:
        return {"originals": [], "reason": str(error)}
    except (OSError, TransferError):
        return {
            "originals": [],
            "reason": "La Pi no pudo comprobar el origen o los destinos.",
        }


class RemoveOriginal(Contract):
    path: str = Field(min_length=1, max_length=2048)
    confirmed: Literal[True]


@app.post("/api/v1/assets/{checksum}/originals/remove")
def delete_original(
    checksum: Checksum, body: RemoveOriginal, relay=Depends(authenticated)
):
    try:
        remove_original(relay, checksum, body.path)
    except OriginalError as error:
        raise HTTPException(409, str(error)) from error
    except TransferError as error:
        raise HTTPException(
            409, "La Pi no pudo verificar la copia remota. Conserva el original."
        ) from error
    except (OSError, subprocess.SubprocessError) as error:
        raise HTTPException(
            409,
            "Comprueba el estado del dispositivo externo antes de volver a intentarlo.",
        ) from error
    return {"status": "removed"}


class JobAction(Contract):
    action: str


@app.post("/api/v1/jobs/{job_id}")
def job_action(job_id: int, change: JobAction, relay=Depends(authenticated)):
    transitions = {
        "pause": ("PAUSED", ("QUEUED", "RETRY_SCHEDULED")),
        "resume": ("QUEUED", ("PAUSED", "FAILED")),
        "cancel": ("CANCELLED", ("QUEUED", "PAUSED", "FAILED", "RETRY_SCHEDULED")),
    }
    if change.action not in transitions:
        raise HTTPException(422, "Unknown action")
    state, allowed = transitions[change.action]
    placeholders = ",".join("?" for _ in allowed)
    with relay.catalog.connect() as db:
        updated = db.execute(
            f"""UPDATE job SET status=?, next_at=0,
            error=CASE WHEN ?='CANCELLED' AND EXISTS (SELECT 1 FROM multipart_upload WHERE job_id=job.id)
            THEN 'multipart_cleanup_pending' ELSE NULL END WHERE id=?
            AND (status IN ({placeholders}) OR (status='UPLOADING' AND ? IN ('PAUSED','CANCELLED')
            AND EXISTS (SELECT 1 FROM multipart_upload WHERE job_id=job.id AND phase='uploading')))
            AND (?='CANCELLED' OR target<>'')""",
            (state, state, job_id, *allowed, state, state),
        ).rowcount
    if not updated:
        raise HTTPException(409, "Job state has changed")
    return {"status": state}


class Preview(Contract):
    asset: Checksum | None = None
    rules: list[Rule] | None = Field(default=None, max_length=100)


@app.post("/api/v1/rules/preview")
def preview(body: Preview, relay=Depends(authenticated)):
    asset = {**DUMMY, "device_id": relay.id, "size": 1536}
    if body.asset:
        with relay.catalog.connect() as db:
            row = db.execute(
                "SELECT * FROM asset WHERE sha256=?", (body.asset,)
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Asset unavailable")
            asset = {**relay.catalog.with_metadata(db, row), "device_id": relay.id}
    rules = body.rules if body.rules is not None else relay.config().rules
    return {"asset": asset["name"], "decisions": list(decisions(rules, asset))}


class ManualTransfer(Contract):
    destination: Identifier
    assets: list[Checksum] = Field(min_length=1, max_length=100)


@app.post("/api/v1/transfers/manual")
def manual_transfer(body: ManualTransfer, relay=Depends(authenticated)):
    queued = 0
    checksums = list(dict.fromkeys(body.assets))
    with relay.lock, relay.catalog.connect() as db:
        config = relay.config()
        if body.destination not in {item.id for item in config.destinations}:
            raise HTTPException(404, "Destination unavailable")
        for checksum in checksums:
            row = db.execute(
                "SELECT * FROM asset WHERE sha256=?", (checksum,)
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Asset unavailable")
            asset = {**relay.catalog.with_metadata(db, row), "device_id": relay.id}
            try:
                target = remote_path(Rule(destination=body.destination).path, asset)
            except ValueError as exc:
                raise HTTPException(422, "Invalid destination path") from exc
            queued += relay.catalog.enqueue(
                db, checksum, Decision(body.destination, "upload", target, 0)
            )
    return {"queued": queued, "existing": len(checksums) - queued}


@app.get("/api/v1/storage")
def storage(relay=Depends(authenticated)):
    with relay.catalog.connect() as db:
        total, used = db.execute(
            "SELECT count(*),coalesce(sum(size),0) FROM asset"
        ).fetchone()
    policy = relay.config()
    return {
        "assets": total,
        "used_bytes": used,
        "free_bytes": shutil.disk_usage(relay.catalog.media).free,
        "quota_mib": policy.storage_quota_mib,
        "reserve_mib": policy.policy.min_free_mib,
        "import_error": relay.scan_error,
    }


@app.get("/api/v1/settings")
def settings(relay=Depends(authenticated)):
    return serialized(relay.config())


@app.put("/api/v1/settings")
def update_settings(
    config: EdgeConfig, apply_existing: bool = True, relay=Depends(authenticated)
):
    with relay.lock:
        current = relay.config()
        existing = {item.id: item for item in current.destinations}
        ids = set()
        try:
            for dest in config.destinations:
                dest.url = endpoint(
                    dest.url, allow_http=os.environ.get("MEDIARELAY_ALLOW_HTTP") == "1"
                )
                if dest.kind == "s3" and (
                    not dest.username
                    or not re.fullmatch(
                        r"[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]", dest.bucket
                    )
                ):
                    raise ValueError("S3 requires an access key and bucket name")
                if dest.id in ids:
                    raise ValueError("Duplicate destination")
                ids.add(dest.id)
                previous = existing.get(dest.id)
                if previous and (
                    previous.kind,
                    previous.url,
                    previous.bucket,
                    previous.region,
                ) != (dest.kind, dest.url, dest.bucket, dest.region):
                    raise ValueError("Use a new destination ID when changing endpoint")
                if (
                    previous
                    and not dest.secret.get_secret_value()
                    and previous.username == dest.username
                ):
                    dest.secret = previous.secret
                if not dest.secret.get_secret_value():
                    raise ValueError("Destination credentials are required")
            for rule in config.rules:
                if rule.destination not in ids:
                    raise ValueError("Unknown rule destination")
                if rule.action != "ignore":
                    remote_path(rule.path, DUMMY)
            relay.save(
                config,
                (
                    current.policy,
                    current.enable_ptp,
                    current.storage_quota_mib,
                    current.hotspot_mode,
                )
                != (
                    config.policy,
                    config.enable_ptp,
                    config.storage_quota_mib,
                    config.hotspot_mode,
                ),
                apply_existing,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return serialized(config)


class Link(Contract):
    url: str | None = Field(default=None, max_length=1024)
    name: str = Field(min_length=1, max_length=64)


@app.post("/api/v1/link")
def link(body: Link, relay=Depends(authenticated)):
    try:
        url = endpoint(body.url or relay.default_server_url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with relay.lock:
        current = json.loads(relay.catalog.get("connection", "{}"))
        if current.get("url") == url:
            if current.get("paired"):
                return {"status": "paired"}
            if current.get("name") == body.name:
                return {"status": "starting"}
        connection = json.dumps({"url": url, "name": body.name, "proof": token()})
        with relay.catalog.connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO settings VALUES (?,?)",
                [
                    ("connection", connection),
                    ("policy_revision", "0"),
                    ("local_changes", "1"),
                    ("config_conflict", "0"),
                ],
            )
        relay.catalog.set("management_receipt", "null")
        relay.server_connected = False
    return {"status": "starting"}


@app.delete("/api/v1/link")
def unlink(relay=Depends(authenticated)):
    with relay.lock:
        relay.catalog.set("connection", "{}")
        relay.server_connected = False
    return {"status": "unlinked"}


@app.post("/api/v1/settings/accept-remote")
def accept_remote(relay=Depends(authenticated)):
    relay.catalog.set("local_changes", "0")
    return {"status": "scheduled"}


class WiFi(Contract):
    ssid: str = Field(min_length=1, max_length=32)
    password: SecretStr = SecretStr("")
    priority: int = Field(default=10, ge=0, le=100)
    save_only: bool = False
    security: Literal["personal", "sae", "open"] = "personal"
    hidden: bool = False


@app.get("/api/v1/network")
def network(relay=Depends(authenticated)):
    return {
        **network_request("GET", "/status"),
        "desired_hotspot_mode": relay.config().hotspot_mode,
    }


class HotspotPolicy(Contract):
    mode: HotspotMode


class HotspotAccess(Contract):
    security: Literal["personal", "open"]
    password: SecretStr = Field(default=SecretStr(""), max_length=63)


@app.post("/api/v1/network/policy", status_code=202)
def set_hotspot_policy(body: HotspotPolicy, relay=Depends(authenticated)):
    with relay.lock:
        config = relay.config()
        if config.hotspot_mode != body.mode:
            relay.save(
                config.model_copy(update={"hotspot_mode": body.mode}), True, False
            )
    return {"status": "scheduled", "mode": body.mode}


@app.post("/api/v1/network/hotspot", status_code=202)
def set_hotspot_access(body: HotspotAccess, relay=Depends(authenticated)):
    return network_request(
        "POST",
        "/hotspot",
        {"security": body.security, "password": body.password.get_secret_value()},
    )


@app.get("/api/v1/network/scan")
def network_scan(relay=Depends(authenticated)):
    return network_request("GET", "/scan")


@app.get("/api/v1/network/known")
def network_known(relay=Depends(authenticated)):
    return network_request("GET", "/known")


@app.post("/api/v1/network")
def network_join(body: WiFi, relay=Depends(authenticated)):
    return network_request(
        "POST",
        "/join",
        {
            "ssid": body.ssid,
            "password": body.password.get_secret_value(),
            "priority": body.priority,
            **({"save_only": True} if body.save_only else {}),
            **({"security": body.security} if body.security != "personal" else {}),
            **({"hidden": True} if body.hidden else {}),
        },
    )


class SelectWiFi(Contract):
    identifier: UUID


@app.post("/api/v1/network/select", status_code=202)
def network_select(body: SelectWiFi, relay=Depends(authenticated)):
    return network_request("POST", "/select", {"identifier": str(body.identifier)})


def network_request(method, path, body=None):
    socket = os.environ.get(
        "MEDIARELAY_NETWORK_SOCKET", "/run/mediarelay-network/network.sock"
    )
    try:
        with httpx.Client(
            transport=httpx.HTTPTransport(uds=socket), timeout=5
        ) as client:
            response = client.request(method, "http://localhost" + path, json=body)
    except httpx.RequestError as exc:
        raise HTTPException(503, "La gestión Wi-Fi local no está disponible.") from exc
    if response.is_error:
        errors = {
            "hotspot_radio_reserved": "Pon el punto de acceso en modo de recuperación para usar esta radio como cliente.",
            "network_operation_pending": "Hay un cambio de red en curso. Inténtalo en unos segundos.",
            "invalid_network_request": "Revisa el nombre de la red y la contraseña.",
            "portal_unavailable": "El modo abierto necesita el portal local activo.",
            "scan_unavailable": "La radio no pudo buscar redes. Puedes introducir el nombre a mano.",
        }
        try:
            code = response.json().get("error")
        except ValueError:
            code = None
        raise HTTPException(
            response.status_code,
            errors.get(code, "No se pudo aplicar el cambio de red."),
        )
    return response.json()


def management_snapshot(relay):
    with relay.lock:
        current = {
            "configuration": serialized(relay.config()),
            "revision": relay.catalog.get("management_revision"),
            "jobs": jobs(offset=0, asset=None, relay=relay)[:32],
        }
    try:
        current["network"] = network(relay)
        current["known"] = network_known(relay)
    except HTTPException:
        pass
    if relay.management_scan is not None:
        current["scan"] = relay.management_scan
    return current


def apply_management(relay, connection, change):
    identifier = str(UUID(change["id"]))
    operation = change["operation"]
    values = change["values"]
    result = "applied"
    with relay.lock:
        if relay.catalog.get("connection") != connection:
            return
        try:
            if operation == "config.update":
                if values.get("revision") != relay.catalog.get("management_revision"):
                    raise HTTPException(409)
                update_settings(
                    EdgeConfig.model_validate(values["configuration"]),
                    bool(values.get("apply_existing", False)),
                    relay,
                )
            elif operation == "network.join":
                network_join(WiFi.model_validate(values), relay)
                result = "sent"
            elif operation == "network.select":
                network_select(SelectWiFi.model_validate(values), relay)
                result = "sent"
            elif operation == "network.scan":
                relay.management_scan = network_scan(relay)
            elif operation == "network.policy":
                set_hotspot_policy(HotspotPolicy.model_validate(values), relay)
            elif operation == "hotspot.update":
                set_hotspot_access(HotspotAccess.model_validate(values), relay)
                result = "sent"
            elif operation == "job.action":
                job_action(
                    int(values["id"]),
                    JobAction.model_validate({"action": values["action"]}),
                    relay,
                )
            else:
                result = "rejected"
        except HTTPException as error:
            result = (
                "conflict"
                if error.status_code == 409
                else "unavailable"
                if error.status_code >= 500
                else "rejected"
            )
        except (ValidationError, TypeError, ValueError, KeyError):
            result = "rejected"
        relay.catalog.set(
            "management_receipt", json.dumps({"id": identifier, "outcome": result})
        )
