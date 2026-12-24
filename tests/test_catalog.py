import hashlib
from pathlib import Path

import httpx
import pytest

from mediarelay.catalog import Catalog, StorageFull
from mediarelay.connectors import TransferError, WebDAV, remote_path
from mediarelay.contracts import Destination, EdgeConfig, Rule


def test_import_and_recover_independent_destinations(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    original = source / "photo.nef"
    original.write_bytes(b"fixture bytes")
    (source / "linked.nef").symlink_to(original)
    state = tmp_path / "state"
    state.mkdir()
    config = EdgeConfig(
        rules=[Rule(destination="one"), Rule(destination="two", priority=3)]
    )
    catalog = Catalog(state)
    assert catalog.import_file(source, original, "card", config, "device")
    assert not catalog.import_file(source, original, "card", config, "device")
    assert not catalog.import_file(
        source, source / "linked.nef", "card", config, "device"
    )
    first, asset = catalog.claim()
    assert first["destination"] == "two"
    assert catalog.asset_file(asset["sha256"]).read_bytes() == original.read_bytes()
    catalog = Catalog(state)
    recovered, _ = catalog.claim()
    assert recovered["id"] == first["id"]
    catalog.finish(recovered, error=TransferError("destination_unavailable"))
    second, _ = catalog.claim()
    assert second["destination"] == "one"
    catalog.finish(second, reference="verified")
    assert catalog.claim() is None
    assert original.read_bytes() == b"fixture bytes"


def test_webdav_reconciles_ambiguous_retry_without_overwriting(tmp_path):
    content = b"fixture bytes"
    asset = {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}
    file = tmp_path / "fixture.jpg"
    file.write_bytes(content)
    writes = []

    def respond(request):
        if request.method == "MKCOL":
            return httpx.Response(405)
        if request.method == "PUT":
            assert request.headers["If-None-Match"] == "*"
            assert request.url.path.endswith(".part")
            writes.append(request.read())
            return httpx.Response(201)
        if request.method == "MOVE":
            assert request.headers["Overwrite"] == "F"
            assert request.headers["Destination"].endswith("/photos/fixture.jpg")
            return httpx.Response(412)
        if request.method == "DELETE":
            assert request.url.path.endswith(".part")
            return httpx.Response(204)
        assert request.method == "GET"
        return httpx.Response(200, content=content)

    config = Destination(
        id="dav", kind="webdav", url="https://example.test/space", secret="test"
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        assert (
            WebDAV(config, http).upload(asset, file, "photos/fixture.jpg")
            == "photos/fixture.jpg"
        )
    assert writes == [content]


def test_webdav_waits_for_postprocessing_without_reuploading(tmp_path, monkeypatch):
    content = b"fixture"
    original = tmp_path / "photo.jpg"
    original.write_bytes(content)
    asset = {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}
    requests = []

    def respond(request):
        requests.append((request.method, request.url.path))
        if request.method == "PUT":
            assert request.read() == content
            return httpx.Response(201)
        if request.method == "MOVE":
            number = sum(method == "MOVE" for method, _ in requests)
            return httpx.Response(425 if number == 1 else 201)
        assert request.method == "GET"
        number = sum(method == "GET" for method, _ in requests)
        if number == 1:
            return httpx.Response(425)
        return httpx.Response(200, content=content)

    monkeypatch.setattr("mediarelay.connectors.time.sleep", lambda _: None)
    config = Destination(
        id="oc", kind="opencloud", url="https://test.example", secret="test"
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        assert WebDAV(config, http).upload(asset, original, "photo.jpg") == "photo.jpg"
    assert [method for method, _ in requests] == ["PUT", "MOVE", "MOVE", "GET", "GET"]
    assert requests[0][1] == requests[1][1] == requests[2][1]


def test_remote_path_validation():
    asset = {
        "name": "a ?#.jpg",
        "source": "card",
        "sha256": "abc",
        "imported_at": "2026-01-02T00:00:00+00:00",
    }
    assert remote_path("{year}/{original_filename}", asset) == "2026/a%20_%23.jpg"
    with pytest.raises(ValueError):
        remote_path("../{original_filename}", asset)
    assert Path(asset["name"]).suffix == ".jpg"


def test_rule_precedence_and_confirmation(tmp_path):
    photo = tmp_path / "test.NEF"
    photo.write_bytes(b"fixture")
    state = tmp_path / "state"
    state.mkdir()
    catalog = Catalog(state)
    config = EdgeConfig(
        rules=[
            Rule(destination="photos"),
            Rule(
                destination="photos",
                priority=20,
                action="ignore",
                any_of=[{"min_bytes": 6}],
            ),
            Rule(destination="archive", enabled=False, priority=90),
            Rule(
                destination="archive",
                action="confirm",
                any_of=[{"sources": ["other"]}, {"devices": ["dev"], "max_bytes": 7}],
            ),
        ]
    )
    assert catalog.import_file(tmp_path, photo, "card", config, "dev")
    assert catalog.claim() is None
    with catalog.connect() as db:
        jobs = db.execute("SELECT destination,status FROM job").fetchall()
    assert [tuple(row) for row in jobs] == [("archive", "PAUSED")]


def test_quota_does_not_count_an_existing_blob_twice(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    catalog = Catalog(state)
    config = EdgeConfig(storage_quota_mib=1)
    first, duplicate, other = (
        tmp_path / name for name in ("first.jpg", "copy.jpg", "other.jpg")
    )
    content = b"d" * (1 << 20)
    first.write_bytes(content)
    duplicate.write_bytes(content)
    other.write_bytes(b"another file")
    assert catalog.import_file(tmp_path, first, "first", config, "dev")
    assert not catalog.import_file(tmp_path, duplicate, "second", config, "dev")
    with pytest.raises(StorageFull, match="storage_quota"):
        catalog.import_file(tmp_path, other, "second", config, "dev")
    assert other.read_bytes() == b"another file"
