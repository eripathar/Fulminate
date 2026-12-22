from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
import sqlite3
import threading
from weakref import WeakValueDictionary

from .file_records import IndexUnavailableError

SCHEMA_VERSION = 1
BUSY_TIMEOUT_SECONDS = 5.0
_locks_guard = threading.Lock()
_locks: dict[str, threading.RLock] = {}
_connections = WeakValueDictionary()


@dataclass
class _ConnectionUse:
    lock: threading.Lock = field(default_factory=threading.Lock)
    active: int = 0


def _connection_use(path: Path) -> _ConnectionUse:
    key = str(path.resolve()).casefold()
    with _locks_guard:
        use = _connections.get(key)
        if use is None:
            use = _ConnectionUse()
            _connections[key] = use
        return use


@contextmanager
def exclusive_replacement(db_path: Path):
    use = _connection_use(db_path)
    with use.lock:
        if use.active:
            raise ValueError("The file index is currently in use. Wait for open work to finish and retry Rebuild index.")
        yield

SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS download_availability_files (
        file_path TEXT PRIMARY KEY, gstin TEXT, gstin_folder TEXT NOT NULL,
        fy TEXT NOT NULL, period TEXT NOT NULL, column_key TEXT NOT NULL,
        return_type TEXT NOT NULL, file_format TEXT NOT NULL, file_name TEXT,
        file_size_bytes INTEGER NOT NULL DEFAULT 0, health_state TEXT NOT NULL,
        is_multipart INTEGER NOT NULL DEFAULT 0, part_number INTEGER, total_parts INTEGER,
        last_seen_at TEXT, deleted_at TEXT, artifact_id TEXT NOT NULL UNIQUE,
        sha256 TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL,
        group_complete INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS download_availability_state (
        state_key TEXT PRIMARY KEY, state_value TEXT, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS download_availability_sync (
        gstin_folder TEXT PRIMARY KEY, sync_in_progress INTEGER NOT NULL DEFAULT 0,
        last_synced_at TEXT, last_error TEXT)""",
    """CREATE INDEX IF NOT EXISTS idx_download_availability_lookup
        ON download_availability_files (gstin_folder, fy, period, column_key)""",
)


def client_index_lock(db_path: Path) -> threading.RLock:
    key = str(Path(db_path).resolve()).casefold()
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


@contextmanager
def connection(db_path: Path, *, write: bool = False):
    path = Path(db_path).resolve()
    con = None
    use = _connection_use(path)
    with use.lock:
        use.active += 1
    try:
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_SECONDS)
            # Local storage: rollback journal keeps the index in one database file.
            con.execute("PRAGMA journal_mode=DELETE")
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise IndexUnavailableError("The file index needs rebuilding. Use Rebuild index.", rebuild_required=True)
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version not in {0, SCHEMA_VERSION}:
                raise IndexUnavailableError("This file index needs a compatible application version.")
            if version == 0:
                for statement in SCHEMA_STATEMENTS:
                    con.execute(statement)
                con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                con.commit()
        else:
            con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=BUSY_TIMEOUT_SECONDS)
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version not in {0, SCHEMA_VERSION}:
                raise IndexUnavailableError("This file index needs a compatible application version.")
            if version != SCHEMA_VERSION:
                raise IndexUnavailableError("The file index needs rebuilding. Use Rebuild index.", rebuild_required=True)
        yield con
        if write:
            con.commit()
    except sqlite3.DatabaseError as exc:
        if con is not None and write:
            con.rollback()
        code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
        damaged = code in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_ERROR}
        message = "The file index needs rebuilding. Use Rebuild index." if damaged else "The file index is unavailable. Check disk space and folder access, then retry Rescan files."
        raise IndexUnavailableError(message, rebuild_required=damaged) from exc
    except Exception:
        if con is not None and write:
            con.rollback()
        raise
    finally:
        try:
            if con is not None:
                con.close()
        finally:
            with use.lock:
                use.active -= 1
