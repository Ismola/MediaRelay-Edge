import json
import time

import httpx
from fastapi.testclient import TestClient

from mediarelay.edge import Relay
from mediarelay.edge import app as edge


def test_edge_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIARELAY_STATE", str(tmp_path))
    with TestClient(edge) as client:
        assert client.get("/readyz").status_code == 200
        assert client.get("/api/v1/status").status_code == 401
        auth = {
            "Authorization": "Bearer " + (tmp_path / "access-token").read_text().strip()
        }
        status = client.get("/api/v1/status", headers=auth).json()
        assert status["device"] and not status["pairing"]["paired"]
        assert client.post("/api/v1/import", json={}, headers=auth).status_code == 200
        assert client.get("/api/v1/assets/" + "a" * 64, headers=auth).status_code == 404


def test_default_and_alternate_server_linking(tmp_path, monkeypatch):
    async def offline(self):
        pass

    monkeypatch.setattr(Relay, "sync", offline)
    monkeypatch.setenv("MEDIARELAY_STATE", str(tmp_path))
    monkeypatch.delenv("MEDIARELAY_DEFAULT_SERVER_URL", raising=False)
    with TestClient(edge) as client:
        relay = client.app.state.relay
        auth = {"Authorization": "Bearer " + relay.access}
        status = client.get("/api/v1/status", headers=auth).json()
        assert status["default_server_url"] == "https://mediarelay.ismola.dev"
        assert not status["pairing"]["url"]

        assert client.post(
            "/api/v1/link", json={"name": "Pi"}, headers=auth
        ).json() == {"status": "starting"}
        connection = json.loads(relay.catalog.get("connection"))
        assert connection["url"] == status["default_server_url"]
        connection["paired"] = True
        relay.catalog.set("connection", json.dumps(connection))
        assert client.post(
            "/api/v1/link", json={"name": "Pi"}, headers=auth
        ).json() == {"status": "paired"}
        assert json.loads(relay.catalog.get("connection")) == connection

        alternate = "https://relay.example.test"
        assert client.post(
            "/api/v1/link", json={"name": "Pi", "url": alternate + "/"}, headers=auth
        ).json() == {"status": "starting"}
        new_connection = json.loads(relay.catalog.get("connection"))
        assert new_connection["url"] == alternate
        assert new_connection["proof"] != connection["proof"]
        assert relay.id == status["device"]

    monkeypatch.setenv("MEDIARELAY_DEFAULT_SERVER_URL", alternate + "/")
    with TestClient(edge) as client:
        assert (
            client.get("/api/v1/status", headers=auth).json()["default_server_url"]
            == alternate
        )


def test_initial_pairing_exposes_code_locally_and_in_logs(
    tmp_path, monkeypatch, caplog
):
    code = "1234567890abcdef"

    async def pair(self, url, *, json):
        assert url == "https://relay.example.test/api/v1/pair"
        assert json["name"] == "Test Pi"
        return httpx.Response(
            200,
            json={"paired": False, "code": code},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", pair)
    monkeypatch.setenv("MEDIARELAY_STATE", str(tmp_path))
    monkeypatch.setenv("MEDIARELAY_AUTO_PAIR", "1")
    monkeypatch.setenv("MEDIARELAY_DEFAULT_SERVER_URL", "https://relay.example.test")
    monkeypatch.setenv("MEDIARELAY_DEVICE_NAME", "Test Pi")
    with caplog.at_level("INFO", logger="mediarelay.edge"), TestClient(edge) as client:
        auth = {"Authorization": "Bearer " + client.app.state.relay.access}
        for _ in range(25):
            pairing = client.get("/api/v1/status", headers=auth).json()["pairing"]
            if pairing["code"] == code:
                break
            time.sleep(0.02)
        assert pairing["code"] == code
        assert "Código de vinculación: " + code in caplog.text
        assert client.get("/api/v1/status").status_code == 401


def test_preview_manual_transfer_and_destination_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIARELAY_STATE", str(tmp_path))
    file = tmp_path / "original.jpg"
    file.write_bytes(b"test jpg")
    with TestClient(edge) as client:
        relay = client.app.state.relay
        relay.stop.set()
        auth = {"Authorization": "Bearer " + relay.access}
        assert relay.catalog.import_file(
            tmp_path, file, "manual", relay.config(), relay.id
        )
        settings = client.get("/api/v1/settings", headers=auth).json()
        target = {
            "id": "test",
            "kind": "webdav",
            "url": "https://first.example.test/",
            "secret": "example",
        }
        settings["destinations"] = [target]
        assert (
            client.put(
                "/api/v1/settings?apply_existing=false", json=settings, headers=auth
            ).status_code
            == 200
        )
        selected = client.get(
            "/api/v1/assets?extension=JPG&source=manual", headers=auth
        ).json()
        checksum = selected[0]["sha256"]
        response = client.post(
            "/api/v1/rules/preview",
            headers=auth,
            json={
                "asset": checksum,
                "rules": [
                    {"destination": "test", "path": "Photos/{original_filename}"}
                ],
            },
        )
        assert response.json()["decisions"][0]["target"] == "Photos/original.jpg"
        assert client.get("/api/v1/jobs", headers=auth).json() == []
        request = {"destination": "test", "assets": [checksum]}
        assert (
            client.post("/api/v1/transfers/manual", headers=auth, json=request).json()[
                "queued"
            ]
            == 1
        )
        assert (
            client.post("/api/v1/transfers/manual", headers=auth, json=request).json()[
                "existing"
            ]
            == 1
        )
        settings["destinations"] = []
        assert (
            client.put("/api/v1/settings", headers=auth, json=settings).status_code
            == 200
        )
        settings["destinations"] = [{**target, "url": "https://other.example.test"}]
        assert (
            client.put("/api/v1/settings", headers=auth, json=settings).status_code
            == 422
        )
        assert client.get("/api/v1/storage", headers=auth).json()["assets"] == 1


def test_gallery_preview_and_camera_metadata(tmp_path, monkeypatch):
    import io

    from PIL import Image

    monkeypatch.setenv("MEDIARELAY_STATE", str(tmp_path))
    original = tmp_path / "original.jpg"
    exif = Image.Exif()
    exif[271] = "Example"
    exif[272] = "Example Camera"
    exif[306] = "2024:07:08 09:00:00"
    Image.new("RGB", (800, 600)).save(original, exif=exif)
    with TestClient(edge) as client:
        relay = client.app.state.relay
        relay.stop.set()
        auth = {"Authorization": "Bearer " + relay.access}
        assert relay.catalog.import_file(
            tmp_path, original, "usb", relay.config(), relay.id
        )
        image = client.get("/api/v1/assets", headers=auth).json()[0]
        assert image["metadata"]["camera_model"] == "Example Camera"
        assert image["metadata"]["capture_date"] == "2024-07-08"
        route = f"/api/v1/assets/{image['sha256']}/thumbnail"
        assert client.get(route).status_code == 401
        result = client.get(route, headers=auth)
        assert (
            result.status_code == 200 and result.headers["content-type"] == "image/jpeg"
        )
        preview = Image.open(io.BytesIO(result.content))
        assert preview.size == (480, 360) and not preview.getexif()
