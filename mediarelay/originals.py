import ctypes
import errno
import hashlib
import os
import re
import stat
import tempfile
from pathlib import PurePosixPath
from uuid import uuid4

from .catalog import source_parent
from .connectors import CHUNK, verify_remote
from .sources import camera_serial, discover_ptp, gphoto, mounted_usb
from .web import digest


class OriginalError(Exception):
    pass


def verified(stream, asset):
    checksum = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: stream.read(CHUNK), b""):
        size += len(chunk)
        if size > asset["size"]:
            raise OriginalError("El original ha cambiado.")
        checksum.update(chunk)
    if size != asset["size"] or checksum.hexdigest() != asset["sha256"]:
        raise OriginalError("La copia comprobada no coincide con el original.")


def writable_usb(relay):
    selected = os.environ.get("MEDIARELAY_WRITABLE_USB_SOURCES", "").split(",")
    return {
        label: mount
        for folder in relay.folders.values()
        for label, mount in mounted_usb(folder).items()
        if label in selected
        and not os.statvfs(mount).f_flag & os.ST_RDONLY
        and os.access(mount, os.W_OK)
    }


def plan(relay, checksum):
    with relay.catalog.connect() as db:
        asset = db.execute("SELECT * FROM asset WHERE sha256=?", (checksum,)).fetchone()
        if asset is None:
            raise OriginalError("La foto no está en la Pi.")
        jobs = db.execute(
            "SELECT destination,target,status,reference FROM job WHERE sha256=? ORDER BY id",
            (checksum,),
        ).fetchall()
        suffix = "/" + asset["name"]
        paths = [
            row["path"]
            for row in db.execute(
                "SELECT path FROM seen WHERE source=? AND (path=? OR substr(path,-?)=?) ORDER BY path LIMIT 50",
                (asset["source"], asset["name"], len(suffix), suffix),
            )
        ]
    if not relay.config().allow_original_delete:
        raise OriginalError(
            "Activa la eliminación verificada en los ajustes de almacenamiento."
        )
    if not jobs or any(
        job["status"] != "COMPLETED" or not job["reference"] for job in jobs
    ):
        raise OriginalError("Espera a que terminen los envíos de esta foto.")
    return (
        dict(asset),
        [
            (relay.destination_for(job["destination"]), job["target"], job["reference"])
            for job in jobs
        ],
        paths,
    )


def location_kind(relay, source):
    if source.startswith("ptp-") and relay.config().enable_ptp:
        return "camera"
    if source in writable_usb(relay):
        return "usb"
    raise OriginalError("El origen no está habilitado para eliminar archivos.")


def camera_location(source, reference):
    path = PurePosixPath(reference)
    if not path.is_absolute() or len(path.parts) < 3 or ".." in path.parts:
        raise OriginalError("El origen de la cámara no es válido.")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.[A-Za-z0-9]{1,12}", path.name):
        raise OriginalError(
            "La cámara no permite verificar este nombre de forma segura."
        )
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in path.parts[1:-1]):
        raise OriginalError("La carpeta de la cámara no es compatible.")
    ports = [
        port
        for port in discover_ptp()
        if (serial := camera_serial(port)) and "ptp-" + digest(serial)[:16] == source
    ]
    if len(ports) != 1:
        raise OriginalError("Conecta la cámara original para verificar la foto.")
    return ports[0], str(path.parent), path.name


def remove_camera(relay, asset, reference):
    port, folder, name = camera_location(asset["source"], reference)
    serial = camera_serial(port)
    with tempfile.TemporaryFile(dir=relay.catalog.temp) as staging:
        gphoto(
            "--port",
            port,
            "--folder",
            folder,
            "--no-recurse",
            "--stdout",
            "--get-file",
            name,
            output=staging,
            limit=asset["size"],
            timeout=180,
        )
        staging.seek(0)
        verified(staging, asset)
    if not serial or serial != camera_serial(port):
        raise OriginalError("La cámara se desconectó durante la comprobación.")
    gphoto("--port", port, "--folder", folder, "--no-recurse", "--delete-file", name)


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def restore_usb(held, original, parent):
    # Keep a changed file in the holding folder if the original name has been reused.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int
    if rename(held, b"original", parent, os.fsencode(original), 1) != 0:
        problem = ctypes.get_errno() or errno.EIO
        raise OSError(problem, os.strerror(problem))


def remove_usb(mount, asset, reference):
    parts = PurePosixPath(reference).parts
    if (
        not parts
        or reference.startswith("/")
        or any(part in {"..", "."} for part in parts)
    ):
        raise OriginalError("La ruta del USB no es válida.")
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with source_parent(mount, parts) as parent:
        name = parts[-1]
        with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise OriginalError("El origen del USB ya no es un archivo.")
            verified(stream, asset)
            if fingerprint(
                os.stat(name, dir_fd=parent, follow_symlinks=False)
            ) != fingerprint(before):
                raise OriginalError("El archivo USB cambió durante la comprobación.")
            quarantine = ".mediarelay-" + uuid4().hex
            os.mkdir(quarantine, 0o700, dir_fd=parent)
            try:
                held = os.open(
                    quarantine,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=parent,
                )
                try:
                    os.rename(name, "original", src_dir_fd=parent, dst_dir_fd=held)
                    try:
                        with os.fdopen(
                            os.open("original", flags, dir_fd=held), "rb"
                        ) as moved:
                            moved_info = os.fstat(moved.fileno())
                            if not stat.S_ISREG(moved_info.st_mode) or fingerprint(
                                moved_info
                            ) != fingerprint(before):
                                raise OriginalError(
                                    "El archivo USB cambió durante la comprobación."
                                )
                            verified(moved, asset)
                        os.unlink("original", dir_fd=held)
                    except (OriginalError, OSError):
                        try:
                            restore_usb(held, name, parent)
                        except (AttributeError, OSError) as exc:
                            raise OriginalError(
                                "El archivo sigue en la carpeta "
                                + quarantine
                                + " del USB."
                            ) from exc
                        raise
                finally:
                    os.close(held)
            finally:
                try:
                    os.rmdir(quarantine, dir_fd=parent)
                except OSError:
                    pass
            os.fsync(parent)


def list_originals(relay, checksum):
    asset, _, paths = plan(relay, checksum)
    kind = location_kind(relay, asset["source"])
    return [{"path": path, "kind": kind} for path in paths]


def remove_original(relay, checksum, reference):
    asset, copies, paths = plan(relay, checksum)
    kind = location_kind(relay, asset["source"])
    if reference not in paths:
        raise OriginalError("La Pi no reconoce ese original.")
    with relay.catalog.asset_file(checksum).open("rb") as local:
        verified(local, asset)
    for config, target, remote_reference in copies:
        verify_remote(config, asset, target, remote_reference)
    if not relay.source_lock.acquire(blocking=False):
        raise OriginalError("La Pi está importando fotos. Prueba en unos segundos.")
    try:
        with relay.lock:
            if plan(relay, checksum) != (asset, copies, paths):
                raise OriginalError("La configuración cambió durante la comprobación.")
            if kind == "camera":
                remove_camera(relay, asset, reference)
            else:
                mount = writable_usb(relay).get(asset["source"])
                if mount is None:
                    raise OriginalError(
                        "El USB dejó de estar disponible para escritura."
                    )
                remove_usb(mount, asset, reference)
            with relay.catalog.connect() as db:
                db.execute(
                    "DELETE FROM seen WHERE source=? AND path=?",
                    (asset["source"], reference),
                )
    finally:
        relay.source_lock.release()
