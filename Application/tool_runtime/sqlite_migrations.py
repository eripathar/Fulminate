from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from Application.tool_runtime.sqlite_schema import SCHEMA_SQL, SCHEMA_VERSION

BACKUP_RETENTION_COUNT = 2


def _schema_version(conn: sqlite3.Connection) -> int:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='runtime_meta'"
    ).fetchone()
    if not exists:
        return 0
    row = conn.execute(
        "SELECT value FROM runtime_meta WHERE key='schema_version'"
    ).fetchone()
    return int(row[0]) if row else 0


def _backup_database(conn: sqlite3.Connection, source: Path, version: int) -> Path:
    backup_dir = source.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = backup_dir / f"{source.stem}.v{version}.{stamp}.sqlite3"
    with sqlite3.connect(target) as backup:
        conn.backup(backup)
        result = backup.execute("PRAGMA quick_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError("Tool Runtime database backup verification failed.")
    return target


def prune_database_backups(source: Path, keep: int = BACKUP_RETENTION_COUNT) -> None:
    backup_dir = source.parent / "backups"
    if not backup_dir.is_dir():
        return
    backups = sorted(
        backup_dir.glob(f"{source.stem}.v*.sqlite3"),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
        reverse=True,
    )
    for path in backups[max(0, int(keep)):]:
        path.unlink(missing_ok=True)
    retained = set(backups[:max(0, int(keep))])
    for path in backup_dir.glob(f"{source.stem}.*.sqlite3"):
        if path not in retained:
            path.unlink(missing_ok=True)


def _add_schedule_owner_column(conn: sqlite3.Connection) -> None:
    """Additive and non-destructive: existing schedules keep an empty owner (L16)."""
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(schedules)").fetchall()}
    if columns and "owner_id" not in columns:
        conn.execute("ALTER TABLE schedules ADD COLUMN owner_id TEXT NOT NULL DEFAULT ''")


def migrate(conn: sqlite3.Connection, path: Path) -> None:
    current = _schema_version(conn)
    if current > SCHEMA_VERSION:
        raise RuntimeError(
            f"Tool Runtime database schema {current} is newer than supported schema "
            f"{SCHEMA_VERSION}. Start Fulminate with the newer application version."
        )
    if current == 0:
        conn.executescript(SCHEMA_SQL)
        return
    if current == SCHEMA_VERSION:
        _add_schedule_owner_column(conn)
        return

    # Task terminology is the new canonical development schema. Existing runtime
    # databases contain disposable pre-release execution state, so intentionally
    # rebuild instead of carrying a permanent compatibility migration layer.
    conn.execute("PRAGMA foreign_keys=OFF")
    tables = [
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]
    for table in tables:
        conn.execute(f'DROP TABLE IF EXISTS "{table}"')
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_SQL)
    return
