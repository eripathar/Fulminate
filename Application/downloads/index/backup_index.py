"""Consistent SQLite snapshots for existing client-folder backup workflows."""
from __future__ import annotations

from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .index_database import client_index_lock, connection


def is_index_work_file(path: Path) -> bool:
    return path.parent.name == "database" and path.name in {
        "client.sqlite3-journal", "client.sqlite3-wal", "client.sqlite3-shm",
    }


def write_index_backup_if_needed(archive, path: Path, archive_name: str) -> dict | None:
    if path.name != "client.sqlite3" or path.parent.name != "database":
        return None
    with client_index_lock(path), TemporaryDirectory(prefix="fulminate-index-backup-") as temporary:
        snapshot = Path(temporary) / "client.sqlite3"
        with connection(path) as source, closing(sqlite3.connect(snapshot)) as destination:
            source.backup(destination)
        payload = snapshot.read_bytes()
    archive.writestr(archive_name, payload)
    return {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
