import hashlib
from io import BytesIO

import pytest
from botocore.exceptions import EndpointConnectionError
from botocore.response import StreamingBody

from mediarelay.catalog import Catalog, MultipartCheckpoint, MultipartStopped
from mediarelay.connectors import TransferError
from mediarelay.contracts import Destination, EdgeConfig
from mediarelay.rules import Decision
from mediarelay.s3 import MIB, upload_s3


def test_s3_preserves_completed_parts_after_an_interruption(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    original = tmp_path / "original.mov"
    content = b"a" * (8 * MIB) + b"finish"
    original.write_bytes(content)
    catalog = Catalog(state)
    assert catalog.import_file(tmp_path, original, "usb", EdgeConfig(), "edge")
    checksum = hashlib.sha256(content).hexdigest()
    with catalog.connect() as db:
        catalog.enqueue(db, checksum, Decision("test", "upload", "fixture.mov", 0))
    job, asset = catalog.claim()
    target = Destination(
        id="test",
        kind="s3",
        url="https://test.example",
        secret="test",
        bucket="bucket",
        multipart_threshold_mib=8,
    )

    class Storage:
        calls = []
        uploaded = {}

        def create_multipart_upload(self, **args):
            assert not self.calls
            return {"UploadId": "sequence"}

        def upload_part(self, *, PartNumber, Body, ContentLength, **args):
            self.calls.append(PartNumber)
            if self.calls == [1, 2]:
                raise EndpointConnectionError(endpoint_url=target.url)
            self.uploaded[PartNumber] = Body.read()
            assert len(self.uploaded[PartNumber]) == ContentLength
            return {"ETag": f'"block-{PartNumber}"'}

        def complete_multipart_upload(self, *, IfNoneMatch, MultipartUpload, **args):
            assert IfNoneMatch == "*"
            assert MultipartUpload["Parts"] == [
                {"PartNumber": 1, "ETag": '"block-1"'},
                {"PartNumber": 2, "ETag": '"block-2"'},
            ]

        def get_object(self, **args):
            data = self.uploaded[1] + self.uploaded[2]
            return {
                "ContentLength": len(data),
                "Body": StreamingBody(BytesIO(data), len(data)),
            }

        def close(self):
            pass

    provider = Storage()
    monkeypatch.setattr("mediarelay.s3.s3_client", lambda _: provider)
    progress = MultipartCheckpoint(catalog, job["id"])
    with pytest.raises(TransferError, match="destination_unavailable"):
        upload_s3(
            target,
            asset,
            catalog.asset_file(checksum),
            job["target"],
            checkpoint=progress,
        )
    assert progress.read()[2] == {1: '"block-1"'}

    with catalog.connect() as db:
        db.execute("UPDATE job SET status='PAUSED' WHERE id=?", (job["id"],))
    with pytest.raises(MultipartStopped):
        upload_s3(
            target,
            asset,
            catalog.asset_file(checksum),
            job["target"],
            checkpoint=progress,
        )

    with catalog.connect() as db:
        db.execute("UPDATE job SET status='UPLOADING' WHERE id=?", (job["id"],))
    recovered = Catalog(state)
    job, asset = recovered.claim()
    progress = MultipartCheckpoint(recovered, job["id"])
    reference = upload_s3(
        target,
        asset,
        recovered.asset_file(checksum),
        job["target"],
        checkpoint=progress,
    )
    assert provider.calls == [1, 2, 2]
    recovered.finish(job, reference=reference)
    assert progress.read() is None
