import hashlib

import pytest
from fastapi.testclient import TestClient

from mediarelay.connectors import TransferError
from mediarelay.contracts import Destination, EdgeConfig
from mediarelay.edge import app
from mediarelay.originals import remove_camera
from mediarelay.web import digest


def test_removal_waits_for_current_remote_and_source_checks(tmp_path, monkeypatch):
    state = tmp_path / "state"
    card = tmp_path / "card"
    card.mkdir()
    original = card / "DSC_1234.jpg"
    payload = b"test-media-on-external-device"
    original.write_bytes(payload)
    checksum = hashlib.sha256(payload).hexdigest()
    monkeypatch.setenv("MEDIARELAY_STATE", str(state))
    monkeypatch.setattr(
        "mediarelay.originals.writable_usb", lambda relay: {"usb-card": card}
    )
    with TestClient(app) as client:
        relay = client.app.state.relay
        relay.stop.set()
        authorization = {"Authorization": "Bearer " + relay.access}
        config = EdgeConfig(
            destinations=[
                Destination(
                    id="bak",
                    kind="webdav",
                    url="https://backups.example.test",
                    secret="test-key",
                )
            ]
        )
        relay.save(config, False, False)
        assert relay.catalog.import_file(card, original, "usb-card", config, relay.id)
        base = f"/api/v1/assets/{checksum}/originals"
        body = {"path": original.name, "confirmed": True}
        assert (
            client.post(base + "/remove", headers=authorization, json=body).status_code
            == 409
        )
        config.allow_original_delete = True
        relay.save(config, False, False)
        assert (
            client.post(base + "/remove", headers=authorization, json=body).status_code
            == 409
        )
        with relay.catalog.connect() as db:
            db.execute(
                "INSERT INTO job(sha256,destination,target,priority,status,reference) VALUES (?,?,?,?,?,?)",
                (checksum, "bak", "copy.jpg", 0, "COMPLETED", "copy.jpg"),
            )

        def bad_copy(*args):
            raise TransferError("remote_conflict", False)

        monkeypatch.setattr("mediarelay.originals.verify_remote", bad_copy)
        assert (
            client.post(base + "/remove", headers=authorization, json=body).status_code
            == 409
        )
        assert original.read_bytes() == payload
        monkeypatch.setattr("mediarelay.originals.verify_remote", lambda *args: None)
        assert client.get(base, headers=authorization).json()["originals"] == [
            {"path": original.name, "kind": "usb"}
        ]
        original.write_bytes(b"new-image-on-the-same-device")
        assert (
            client.post(base + "/remove", headers=authorization, json=body).status_code
            == 409
        )
        original.write_bytes(payload)
        assert (
            client.post(
                base + "/remove",
                headers=authorization,
                json={**body, "confirmed": False},
            ).status_code
            == 422
        )
        assert client.post(
            base + "/remove", headers=authorization, json=body
        ).json() == {"status": "removed"}
        assert not original.exists()
        assert relay.catalog.asset_file(checksum).read_bytes() == payload


def test_ptp_requires_original_bytes_and_deletes_by_exact_name(tmp_path, monkeypatch):
    payload = b"test image"
    asset = {
        "source": "ptp-" + digest("fixture-camera")[:16],
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    relay = type("Relay", (), {"catalog": type("Catalog", (), {"temp": tmp_path})()})()
    commands = []
    missing = True

    def gphoto(*args, **kwargs):
        commands.append(args)
        if kwargs.get("output"):
            kwargs["output"].write(b"bad bytes" if missing else payload)

    monkeypatch.setattr("mediarelay.originals.discover_ptp", lambda: ["usb:001,002"])
    monkeypatch.setattr(
        "mediarelay.originals.camera_serial", lambda port: "fixture-camera"
    )
    monkeypatch.setattr("mediarelay.originals.gphoto", gphoto)
    from mediarelay.originals import OriginalError

    with pytest.raises(OriginalError):
        remove_camera(relay, asset, "/store/DCIM/101/DSC_123.jpg")
    assert not any("--delete-file" in command for command in commands)
    missing = False
    remove_camera(relay, asset, "/store/DCIM/101/DSC_123.jpg")
    assert commands[-1][-3:] == ("--no-recurse", "--delete-file", "DSC_123.jpg")
