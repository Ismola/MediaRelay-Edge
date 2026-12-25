import hashlib
from contextlib import closing
from io import BufferedReader, RawIOBase
from urllib.parse import unquote

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ParamValidationError

from .connectors import CHUNK, TransferError

MIB = 1024**2
MAX_PARTS = 10_000
MAX_SINGLE_PUT = 5_000_000_000


def http_status(error):
    return error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")


def error_code(error):
    return error.response.get("Error", {}).get("Code")


class FilePart(RawIOBase):
    def __init__(self, stream, start, length):
        super().__init__()
        self.stream = stream
        self.start = start
        self.length = length
        self.position = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        if whence == 1:
            offset += self.position
        elif whence == 2:
            offset += self.length
        elif whence != 0:
            raise OSError("Invalid seek mode")
        if not 0 <= offset <= self.length:
            raise OSError("Seek outside upload part")
        self.position = offset
        return offset

    def readinto(self, buffer):
        self.stream.seek(self.start + self.position)
        remaining = self.length - self.position
        if not remaining:
            return 0
        count = self.stream.readinto(memoryview(buffer)[:remaining])
        if count == 0:
            raise OSError("Local file ended during upload")
        self.position += count
        return count


class S3:
    def __init__(self, client, config, key):
        self.client = client
        self.location = {"Bucket": config.bucket, "Key": key}
        self.verify_writes = config.mode == "PUSH_WITH_VERIFICATION"

    def verify(self, asset):
        result = self.client.get_object(**self.location)
        checksum = hashlib.sha256()
        with closing(result["Body"]) as body:
            if result.get("ContentLength") != asset["size"]:
                raise TransferError("remote_conflict", False)
            total = 0
            for data in body.iter_chunks(CHUNK):
                total += len(data)
                if total > asset["size"]:
                    raise TransferError("remote_conflict", False)
                checksum.update(data)
        if total != asset["size"] or checksum.hexdigest() != asset["sha256"]:
            raise TransferError("remote_conflict", False)

    def put(self, asset, file):
        try:
            with file.open("rb") as stream:
                self.client.put_object(
                    **self.location,
                    Body=stream,
                    ContentLength=asset["size"],
                    ContentType="application/octet-stream",
                    IfNoneMatch="*",
                )
        except ClientError as error:
            if http_status(error) != 412 or not self.verify_writes:
                raise
        if self.verify_writes:
            self.verify(asset)

    def multipart(self, asset, file, checkpoint):
        checkpoint.require_active()
        state = checkpoint.read()
        if state is None:
            result = self.client.create_multipart_upload(
                **self.location, ContentType="application/octet-stream"
            )
            state = result["UploadId"], "uploading", {}
            checkpoint.start(state[0])
        upload_id, phase, parts = state
        if phase == "committed":
            if self.verify_writes:
                self.verify(asset)
            return
        if phase == "uploading":
            self.upload_parts(asset, file, checkpoint, upload_id, parts)
            checkpoint.phase("completing")
        try:
            self.client.complete_multipart_upload(
                **self.location,
                UploadId=upload_id,
                MultipartUpload={
                    "Parts": [
                        {"PartNumber": number, "ETag": parts[number]}
                        for number in sorted(parts)
                    ]
                },
                IfNoneMatch="*",
            )
        except ClientError as error:
            status = http_status(error)
            if status in {409, 412, 501} or error_code(error) == "InvalidPart":
                self.abort(upload_id)
                checkpoint.clear()
                if status == 412 and self.verify_writes:
                    self.verify(asset)
                    return
            if error_code(error) == "NoSuchUpload":
                if not self.verify_writes:
                    raise TransferError("multipart_result_unknown", False) from error
                try:
                    self.verify(asset)
                except ClientError as verify_error:
                    if http_status(verify_error) == 404:
                        checkpoint.clear()
                        raise TransferError("multipart_session_expired") from error
                    raise
                return
            raise
        checkpoint.phase("committed")
        if self.verify_writes:
            self.verify(asset)

    def upload_parts(self, asset, file, checkpoint, upload_id, parts):
        size = asset["size"]
        part_size = max(
            8 * MIB, ((size + MAX_PARTS * MIB - 1) // (MAX_PARTS * MIB)) * MIB
        )
        try:
            with file.open("rb") as stream:
                for index, offset in enumerate(range(0, size, part_size), start=1):
                    checkpoint.require_active()
                    if index in parts:
                        continue
                    length = min(part_size, size - offset)
                    with BufferedReader(
                        FilePart(stream, offset, length), buffer_size=CHUNK
                    ) as part:
                        result = self.client.upload_part(
                            **self.location,
                            UploadId=upload_id,
                            PartNumber=index,
                            Body=part,
                            ContentLength=length,
                        )
                    parts[index] = result["ETag"]
                    checkpoint.record(index, parts[index])
        except ClientError as error:
            if error_code(error) == "NoSuchUpload":
                checkpoint.clear()
                raise TransferError("multipart_session_expired") from error
            raise

    def abort(self, upload_id):
        try:
            self.client.abort_multipart_upload(**self.location, UploadId=upload_id)
        except (BotoCoreError, ClientError):
            # The bucket lifecycle can expire abandoned parts after an unreachable abort.
            pass


def s3_client(config):
    return boto3.client(
        "s3",
        endpoint_url=config.url,
        region_name=config.region,
        aws_access_key_id=config.username,
        aws_secret_access_key=config.secret.get_secret_value(),
        config=Config(
            connect_timeout=config.timeout_seconds,
            read_timeout=config.timeout_seconds,
            retries={"total_max_attempts": 1},
            s3={"addressing_style": "path"},
        ),
    )


def abort_s3(config, target, upload_id):
    client = s3_client(config)
    try:
        client.abort_multipart_upload(
            Bucket=config.bucket, Key=unquote(target), UploadId=upload_id
        )
    except ClientError as error:
        if error_code(error) != "NoSuchUpload":
            raise TransferError("multipart_abort_failed") from error
    except BotoCoreError as error:
        raise TransferError("multipart_abort_failed") from error
    finally:
        client.close()


def upload_s3(config, asset, file, target, *, checkpoint=None):
    key = unquote(target)
    client = s3_client(config)
    try:
        adapter = S3(client, config, key)
        if checkpoint is not None and (
            asset["size"] >= config.multipart_threshold_mib * MIB
            or checkpoint.read() is not None
        ):
            adapter.multipart(asset, file, checkpoint)
        elif asset["size"] <= MAX_SINGLE_PUT:
            adapter.put(asset, file)
        else:
            raise TransferError("s3_single_put_size_limit", False)
        return key
    except ClientError as error:
        status = http_status(error)
        if status in {401, 403}:
            raise TransferError("destination_auth", False) from error
        if status in {400, 404, 405, 412, 413, 501}:
            raise TransferError(f"destination_http_{status}", False) from error
        raise TransferError("destination_unavailable") from error
    except ParamValidationError as error:
        raise TransferError("s3_unsupported_parameters", False) from error
    except BotoCoreError as error:
        raise TransferError("destination_unavailable") from error
    finally:
        client.close()


def verify_s3(config, asset, key):
    client = s3_client(config)
    try:
        S3(client, config, key).verify(asset)
    except (BotoCoreError, ClientError) as error:
        raise TransferError("destination_unavailable") from error
    finally:
        client.close()
