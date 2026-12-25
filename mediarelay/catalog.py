import hashlib
import json
import os
import random
import shutil
import sqlite3
import stat
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime

from .connectors import CHUNK
from .media import metadata
from .rules import decisions

SCHEMA = """
CREATE TABLE IF NOT EXISTS asset (
    sha256 TEXT PRIMARY KEY, sha1 TEXT NOT NULL, size INTEGER NOT NULL,
    name TEXT NOT NULL, source TEXT NOT NULL, imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asset_metadata (
    sha256 TEXT PRIMARY KEY REFERENCES asset ON DELETE CASCADE,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen (
    source TEXT NOT NULL, path TEXT NOT NULL, fingerprint TEXT NOT NULL,
    PRIMARY KEY (source, path)
);
CREATE TABLE IF NOT EXISTS job (
    id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES asset,
    destination TEXT NOT NULL, target TEXT NOT NULL, priority INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED', attempts INTEGER NOT NULL DEFAULT 0,
    next_at REAL NOT NULL DEFAULT 0, error TEXT, reference TEXT,
    UNIQUE (sha256, destination)
);
CREATE INDEX IF NOT EXISTS job_scheduling ON job(status, next_at, priority);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS destination_identity (id TEXT PRIMARY KEY, endpoint TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS multipart_upload (
    job_id INTEGER PRIMARY KEY REFERENCES job ON DELETE CASCADE,
    upload_id TEXT NOT NULL, phase TEXT NOT NULL DEFAULT 'uploading'
);
CREATE TABLE IF NOT EXISTS multipart_part (
    job_id INTEGER NOT NULL REFERENCES multipart_upload ON DELETE CASCADE,
    number INTEGER NOT NULL, etag TEXT NOT NULL, PRIMARY KEY(job_id,number)
);
"""


class StorageFull(Exception):
    def __init__(self, code="storage_reserve"):
        self.code = code
        super().__init__(code)


class MultipartStopped(Exception):
    pass


@contextmanager
def source_parent(folder, parts):
    """Traverse beneath the trusted mount without following filesystem links."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(folder, flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def open_source(folder, parts):
    with source_parent(folder, parts) as descriptor:
        return os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor
        )


class Catalog:
    def __init__(self, root):
        self.root = root
        self.media = root / "media"
        self.media.mkdir(mode=0o700, exist_ok=True)
        self.temp = self.media / ".temporary"
        self.temp.mkdir(mode=0o700, exist_ok=True)
        for incomplete in self.temp.iterdir():
            if (
                incomplete.name.startswith("camera-")
                and incomplete.is_dir()
                and not incomplete.is_symlink()
            ):
                shutil.rmtree(incomplete)
            elif incomplete.is_file() and incomplete.name.startswith("import-"):
                incomplete.unlink()
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("UPDATE job SET status='QUEUED' WHERE status='UPLOADING'")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "edge.sqlite3", timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def asset_file(self, checksum):
        return self.media / checksum[:2] / checksum

    def seen_source(self, source, path):
        with self.connect() as db:
            return (
                db.execute(
                    "SELECT 1 FROM seen WHERE source=? AND path=?", (source, path)
                ).fetchone()
                is not None
            )

    def import_file(
        self, folder, path, source, config, device_id, fingerprint_path=None
    ):
        relative = fingerprint_path or path.relative_to(folder).as_posix()
        if path.suffix.lower().lstrip(".") not in config.policy.extensions:
            return False
        try:
            fd = open_source(folder, path.relative_to(folder).parts)
        except OSError:
            return False
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(before.st_mode)
                or not 0 < before.st_size <= config.policy.max_asset_mib << 20
            ):
                return False
            fingerprint = (
                f"{before.st_dev}:{before.st_ino}:{before.st_size}:{before.st_mtime_ns}"
            )
            with self.connect() as db:
                old = db.execute(
                    "SELECT fingerprint FROM seen WHERE source=? AND path=?",
                    (source, relative),
                ).fetchone()
            if old and old[0] == fingerprint:
                return False
            return self._copy(
                stream,
                before,
                path.name,
                source,
                relative,
                fingerprint,
                config,
                device_id,
            )

    def _copy(
        self, stream, before, name, source, relative, fingerprint, config, device_id
    ):
        reserve = config.policy.min_free_mib << 20
        if shutil.disk_usage(self.media).free - before.st_size < reserve:
            raise StorageFull
        sha256 = hashlib.sha256()
        sha1 = hashlib.sha1(usedforsecurity=False)
        fd, scratch = tempfile.mkstemp(prefix="import-", dir=self.temp)
        try:
            size = 0
            with os.fdopen(fd, "wb") as target:
                for chunk in iter(lambda: stream.read(CHUNK), b""):
                    size += len(chunk)
                    if (
                        size > before.st_size
                        or shutil.disk_usage(self.media).free < reserve
                    ):
                        raise StorageFull
                    sha256.update(chunk)
                    sha1.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
            if (
                size != before.st_size
                or os.fstat(stream.fileno()).st_mtime_ns != before.st_mtime_ns
            ):
                return False
            asset = {
                "sha256": sha256.hexdigest(),
                "sha1": sha1.hexdigest(),
                "size": size,
                "name": name,
                "source": source,
                "imported_at": datetime.now(UTC).isoformat(),
                "device_id": device_id,
            }
            asset["metadata"] = metadata(scratch, name.rsplit(".", 1)[-1].lower())
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if (
                    config.storage_quota_mib
                    and db.execute(
                        "SELECT 1 FROM asset WHERE sha256=?", (asset["sha256"],)
                    ).fetchone()
                    is None
                ):
                    used = db.execute(
                        "SELECT coalesce(sum(size),0) FROM asset"
                    ).fetchone()[0]
                    if used + size > config.storage_quota_mib << 20:
                        raise StorageFull("storage_quota")
                final = self.asset_file(asset["sha256"])
                final.parent.mkdir(mode=0o700, exist_ok=True)
                os.replace(scratch, final)
                for directory in (final.parent, self.media):
                    fd = os.open(directory, os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                inserted = db.execute(
                    "INSERT OR IGNORE INTO asset VALUES (:sha256,:sha1,:size,:name,:source,:imported_at)",
                    asset,
                ).rowcount
                if asset["metadata"]:
                    db.execute(
                        "INSERT OR IGNORE INTO asset_metadata VALUES (?,?)",
                        (asset["sha256"], json.dumps(asset["metadata"])),
                    )
                self.enqueue_rules(db, asset, config)
                db.execute(
                    "INSERT OR REPLACE INTO seen VALUES (?,?,?)",
                    (source, relative, fingerprint),
                )
            return bool(inserted)
        finally:
            if os.path.exists(scratch):
                os.unlink(scratch)

    @staticmethod
    def with_metadata(db, row):
        metadata_row = db.execute(
            "SELECT payload FROM asset_metadata WHERE sha256=?", (row["sha256"],)
        ).fetchone()
        return {
            **dict(row),
            "metadata": json.loads(metadata_row[0]) if metadata_row else {},
        }

    def enqueue_rules(self, db, asset, config):
        for decision in decisions(config.rules, asset):
            if decision.action == "ignore":
                continue
            self.enqueue(db, asset["sha256"], decision)

    def enqueue(self, db, checksum, decision):
        if decision.error:
            state = "FAILED"
        elif decision.action == "confirm":
            state = "PAUSED"
        else:
            state = "QUEUED"
        return db.execute(
            """INSERT OR IGNORE INTO job(sha256,destination,target,priority,status,error)
            VALUES (?,?,?,?,?,?)""",
            (
                checksum,
                decision.destination,
                decision.target or "",
                decision.priority,
                state,
                decision.error,
            ),
        ).rowcount

    def claim(self):
        with self.connect() as db:
            # One transaction and a single SQLite write serialize claims.
            row = db.execute(
                """UPDATE job SET status='UPLOADING',attempts=attempts+1
                WHERE id=(SELECT id FROM job WHERE status IN ('QUEUED','RETRY_SCHEDULED')
                    AND next_at<=? ORDER BY priority DESC,id LIMIT 1) RETURNING *""",
                (time.time(),),
            ).fetchone()
            if row is None:
                return None
            asset = db.execute(
                "SELECT * FROM asset WHERE sha256=?", (row["sha256"],)
            ).fetchone()
            return dict(row), dict(asset)

    def finish(self, job, reference=None, error=None):
        if error is None:
            status = "COMPLETED"
            next_at = 0
        elif error.retryable:
            status = "RETRY_SCHEDULED"
            next_at = time.time() + min(
                1800, 5 * 2 ** min(job["attempts"], 10)
            ) * random.uniform(0.8, 1.2)
        else:
            status = "FAILED"
            next_at = 0
        with self.connect() as db:
            db.execute(
                "UPDATE job SET status=?,reference=?,error=?,next_at=? WHERE id=? AND status='UPLOADING'",
                (status, reference, error.code if error else None, next_at, job["id"]),
            )
            if status == "COMPLETED":
                db.execute("DELETE FROM multipart_upload WHERE job_id=?", (job["id"],))

    def get(self, key, default=None):
        with self.connect() as db:
            row = db.execute(
                "SELECT value FROM settings WHERE key=?", (key,)
            ).fetchone()
            return row[0] if row else default

    def set(self, key, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))


class MultipartCheckpoint:
    def __init__(self, catalog, job_id):
        self.catalog = catalog
        self.job_id = job_id

    def read(self):
        with self.catalog.connect() as db:
            row = db.execute(
                "SELECT upload_id,phase FROM multipart_upload WHERE job_id=?",
                (self.job_id,),
            ).fetchone()
            if row is None:
                return None
            parts = dict(
                db.execute(
                    "SELECT number,etag FROM multipart_part WHERE job_id=? ORDER BY number",
                    (self.job_id,),
                ).fetchall()
            )
        return row["upload_id"], row["phase"], parts

    def start(self, upload_id):
        with self.catalog.connect() as db:
            db.execute(
                "INSERT INTO multipart_upload(job_id,upload_id) VALUES (?,?)",
                (self.job_id, upload_id),
            )

    def record(self, number, etag):
        with self.catalog.connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO multipart_part VALUES (?,?,?)",
                (self.job_id, number, etag),
            )

    def phase(self, phase):
        with self.catalog.connect() as db:
            changed = db.execute(
                """UPDATE multipart_upload SET phase=? WHERE job_id=? AND EXISTS
                (SELECT 1 FROM job WHERE id=multipart_upload.job_id AND status='UPLOADING')""",
                (phase, self.job_id),
            ).rowcount
        if not changed:
            raise MultipartStopped

    def require_active(self):
        with self.catalog.connect() as db:
            row = db.execute(
                "SELECT status FROM job WHERE id=?", (self.job_id,)
            ).fetchone()
        if row["status"] != "UPLOADING":
            raise MultipartStopped

    def clear(self):
        with self.catalog.connect() as db:
            db.execute("DELETE FROM multipart_upload WHERE job_id=?", (self.job_id,))
