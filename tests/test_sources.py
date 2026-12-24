import subprocess
import threading
from types import SimpleNamespace

from mediarelay.catalog import Catalog
from mediarelay.contracts import EdgeConfig
from mediarelay.sources import discover_ptp, scan_camera


def test_ptp_imports_jpeg_and_nef_without_optional_summary(tmp_path, monkeypatch):
    camera = "usb:001,004"
    contents = {"1": b"synthetic jpeg", "2": b"synthetic nef"}
    operations = []

    def fixture(*args, **kwargs):
        operations.append(args)
        if args == ("--auto-detect",):
            return "Nikon DSC D3000 (PTP mode)     usb:001,004\n"
        if "--summary" in args:
            raise subprocess.CalledProcessError(1, ["gphoto2", "--summary"])
        if "--list-files" in args:
            return """There are 2 files in folder '/store_00010001/DCIM/101D3000'.
#1     DSC_0001.JPG                rd    500 KB image/jpeg
#2     DSC_0001.NEF                rd   9000 KB image/x-nikon-nef
"""
        assert (
            "--get-file" in args and "--stdout" in args and "--delete-file" not in args
        )
        kwargs["output"].write(contents[args[-1]])
        return ""

    relay = SimpleNamespace(
        catalog=Catalog(tmp_path), id="test-edge", stop=threading.Event()
    )
    monkeypatch.setattr("mediarelay.sources.gphoto", fixture)
    monkeypatch.setattr("mediarelay.sources.shutil.which", lambda _: "gphoto2")
    assert discover_ptp() == [camera]
    assert scan_camera(camera, relay, EdgeConfig())
    assert scan_camera(camera, relay, EdgeConfig())
    assert len([args for args in operations if "--get-file" in args]) == 2
    with relay.catalog.connect() as db:
        rows = db.execute("SELECT name,sha256 FROM asset ORDER BY name").fetchall()
    assert [row["name"] for row in rows] == ["DSC_0001.JPG", "DSC_0001.NEF"]
    assert {
        relay.catalog.asset_file(row["sha256"]).read_bytes() for row in rows
    } == set(contents.values())
