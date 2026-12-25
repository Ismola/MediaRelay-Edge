import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .catalog import StorageFull
from .web import digest

LOG = logging.getLogger(__name__)
PORT = re.compile(r"\b(usb:\d{3},\d{3})\s*$")
FOLDER = re.compile(r"^There (?:are|is) \d+ files? in folder '([^']+)'\.")
FILE = re.compile(r"^#(\d+)\s+(.+?)\s{2,}.*$")


def gphoto(*args, timeout=40, limit=None, output=subprocess.PIPE):
    command = ["gphoto2", *args]
    if limit is not None:
        command = ["prlimit", f"--fsize={limit}", "--", *command]
    return subprocess.run(
        command,
        env={**os.environ, "LC_ALL": "C"},
        stdout=output,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=True,
    ).stdout


def discover_ptp():
    if not shutil.which("gphoto2"):
        return []
    try:
        return [
            match[1]
            for line in gphoto("--auto-detect").splitlines()
            if (match := PORT.search(line))
        ]
    except (subprocess.SubprocessError, OSError):
        return []


def camera_serial(port):
    try:
        summary = gphoto("--port", port, "--summary", timeout=12)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"^Serial Number:\s*(.+)$", summary, re.MULTILINE)
    return match[1].strip() if match else None


def scan_camera(port, relay, config, force=False):
    try:
        source = "ptp-" + digest(camera_serial(port) or port)[:16]
        listing = gphoto("--port", port, "--list-files")
        folder = None
        for line in listing.splitlines():
            if match := FOLDER.match(line):
                folder = match[1]
                continue
            match = FILE.match(line)
            if not match or folder is None:
                continue
            index, name = match.groups()
            if (
                Path(name).name != name
                or Path(name).suffix.lower().lstrip(".") not in config.policy.extensions
            ):
                continue
            key = "ptp:" + digest(source + folder + "/" + name)
            reference = folder + "/" + name
            if (
                not force
                and relay.catalog.get(key) == line
                and relay.catalog.seen_source(source, reference)
            ):
                continue
            free = shutil.disk_usage(relay.catalog.temp).free
            available = (free - (config.policy.min_free_mib << 20)) // 2
            if available <= 0:
                raise StorageFull
            maximum = min(available, config.policy.max_asset_mib << 20)
            with tempfile.TemporaryDirectory(
                prefix="camera-", dir=relay.catalog.temp
            ) as staging:
                temp = Path(staging)
                downloaded = temp / name
                with downloaded.open("wb") as stream:
                    gphoto(
                        "--port",
                        port,
                        "--folder",
                        folder,
                        "--stdout",
                        "--get-file",
                        index,
                        output=stream,
                        timeout=180,
                        limit=maximum,
                    )
                if downloaded.stat().st_size == 0:
                    LOG.warning("camera_download_empty")
                    return False
                relay.catalog.import_file(
                    temp, downloaded, source, config, relay.id, reference
                )
                if relay.catalog.seen_source(source, reference):
                    relay.catalog.set(key, line)
        return True
    except (subprocess.SubprocessError, OSError):
        LOG.warning("camera_import_failed")
        return False


def mounted_usb(folder):
    if not folder.is_dir():
        return {}
    return {
        child.name: child
        for child in folder.iterdir()
        if re.fullmatch(r"usb-[A-Za-z0-9_-]{1,32}", child.name)
        and not child.is_symlink()
        and os.path.ismount(child)
    }


def scan_folders(relay, config):
    for source, folder in relay.folders.items():
        if not folder.is_dir() or folder.is_symlink():
            continue
        removable = mounted_usb(folder)
        scan_folder(relay, config, folder, source, removable)
        for label, mount in removable.items():
            scan_folder(relay, config, mount, label, ())


def scan_folder(relay, config, folder, source, skip):
    for parent, directories, files in os.walk(folder, followlinks=False):
        if relay.stop.is_set():
            return
        excluded = skip if Path(parent) == folder else ()
        directories[:] = sorted(
            d for d in directories if not d.startswith(".") and d not in excluded
        )
        for name in sorted(files):
            if relay.stop.is_set():
                return
            if not name.startswith("."):
                relay.catalog.import_file(
                    folder, Path(parent) / name, source, config, relay.id
                )
