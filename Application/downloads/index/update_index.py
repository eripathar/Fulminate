from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .file_locations import decode_file_path_from_storage
from .file_records import AvailabilityFileRow, SourceFileRecord, new_file_id
from .find_files import _revision, get_revision
from .index_database import client_index_lock, connection
from .scan_groups import apply_group_updates, prepare_group_updates


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bump_revision(con) -> str:
    value = str(int(_revision(con)) + 1)
    con.execute("INSERT OR IGNORE INTO download_availability_state VALUES ('instance', ?, ?)", (new_file_id(), _now()))
    con.execute("""INSERT INTO download_availability_state VALUES ('revision', ?, ?)
        ON CONFLICT(state_key) DO UPDATE SET state_value=excluded.state_value, updated_at=excluded.updated_at""", (value, _now()))
    return value


def _context(row) -> tuple:
    return row.gstin_folder, row.period, row.column_key, row.file_size_bytes, row.sha256


def _refresh_two_b(con, db_path: Path, groups: set[tuple[str, str]] | None = None, *, gstr1_groups: set[tuple[str, str]] | None = None) -> None:
    from .gstr1_groups import refresh_groups
    refresh_groups(con, Path(db_path).resolve().parents[2], gstr1_groups)
    from Application.processing.ingestion.gstr2b_files import is_complete_gstr2b_json_set
    from .register_saved_files import file_hash

    root = Path(db_path).resolve().parents[2]
    if groups is None:
        groups = set(con.execute("SELECT DISTINCT gstin_folder, period FROM download_availability_files WHERE column_key='GSTR2B_json'").fetchall())
    for folder, period in groups:
        rows = con.execute("SELECT file_path, sha256 FROM download_availability_files WHERE gstin_folder=? AND period=? AND column_key='GSTR2B_json' AND health_state='available'", (folder, period)).fetchall()
        paths = [Path(decode_file_path_from_storage(root, row[0], gstin_folder=folder)[0]) for row in rows]
        try:
            before = [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
            intact = all(file_hash(path) == row[1] for path, row in zip(paths, rows))
            complete = bool(paths) and intact and is_complete_gstr2b_json_set(paths, expected_period=period)
            complete = complete and before == [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
        except (OSError, ValueError):
            complete = False
        con.execute("UPDATE download_availability_files SET group_complete=? WHERE gstin_folder=? AND period=? AND column_key='GSTR2B_json'", (int(complete), folder, period))


def _save_rows(con, db_path: Path, rows: list[AvailabilityFileRow], *, rescan: bool = False) -> None:
    root = Path(db_path).resolve().parents[2]
    old_rows = con.execute("SELECT file_path, artifact_id, sha256, created_at, source, gstin_folder, period, column_key, file_size_bytes FROM download_availability_files").fetchall()
    existing = {row[0]: row for row in old_rows}
    incoming_paths = {row.file_path for row in rows}
    incoming_counts = Counter(_context(row) for row in rows
                              if row.file_path not in existing or existing[row.file_path][2] != row.sha256)
    absent_by_context: dict[tuple, list[tuple]] = {}
    if rescan:
        for old in old_rows:
            if old[0] not in incoming_paths and not (root / old[0]).exists():
                absent_by_context.setdefault((old[5], old[6], old[7], old[8], old[2]), []).append(old)
    for row in rows:
        decode_file_path_from_storage(root, row.file_path, gstin_folder=row.gstin_folder)
        if row.gstin_folder != Path(db_path).parent.parent.name:
            raise ValueError("The file belongs to a different client.")
        old = existing.get(row.file_path)
        if rescan and row.sha256 and (old is None or old[2] != row.sha256):
            matches = absent_by_context.get(_context(row), [])
            if len(matches) == 1 and incoming_counts[_context(row)] == 1:
                old = matches[0]
                con.execute("DELETE FROM download_availability_files WHERE file_path=?", (old[0],))
        same_bytes = old is not None and bool(row.sha256) and old[2] == row.sha256
        artifact_id = old[1] if same_bytes else new_file_id()
        created_at = old[3] if same_bytes else _now()
        source = old[4] if same_bytes and row.source == "filesystem" else row.source
        values = (row.file_path, row.gstin, row.gstin_folder, row.fy, row.period,
                  row.column_key, row.return_type, row.file_format, row.file_name,
                  row.file_size_bytes, row.health_state, int(row.is_multipart),
                  row.part_number, row.total_parts, _now(), None, artifact_id,
                  row.sha256, source, created_at, 0)
        con.execute("""INSERT INTO download_availability_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(file_path) DO UPDATE SET
            gstin=excluded.gstin, gstin_folder=excluded.gstin_folder, fy=excluded.fy,
            period=excluded.period, column_key=excluded.column_key, return_type=excluded.return_type,
            file_format=excluded.file_format, file_name=excluded.file_name,
            file_size_bytes=excluded.file_size_bytes, health_state=excluded.health_state,
            is_multipart=excluded.is_multipart, part_number=excluded.part_number,
            total_parts=excluded.total_parts, last_seen_at=excluded.last_seen_at,
            deleted_at=NULL, artifact_id=excluded.artifact_id, sha256=excluded.sha256,
            source=excluded.source, created_at=excluded.created_at""", values)


def upsert_file_rows(db_path: Path, rows: Iterable[AvailabilityFileRow]) -> str:
    payload = list({row.file_path: row for row in rows}.values())
    if not payload:
        return get_revision(db_path)
    with client_index_lock(db_path):
        complete = prepare_group_updates(db_path, incoming=payload)
        with connection(db_path, write=True) as con:
            con.execute("BEGIN IMMEDIATE")
            _save_rows(con, db_path, payload)
            apply_group_updates(con, complete)
            return _bump_revision(con)


def replace_client_rows(db_path: Path, gstin_folder: str, rows: Iterable[AvailabilityFileRow],
                        *, complete_paths: set[str] | None = None) -> str:
    payload = list({row.file_path: row for row in rows}.values())
    if any(row.gstin_folder != gstin_folder for row in payload):
        raise ValueError("The scan contains a file for another client.")
    with client_index_lock(db_path), connection(db_path, write=True) as con:
        con.execute("BEGIN IMMEDIATE")
        _save_rows(con, db_path, payload, rescan=True)
        root = Path(db_path).resolve().parents[2]
        incoming = {row.file_path for row in payload}
        baseline = con.execute("SELECT file_path, artifact_id, sha256 FROM download_availability_files WHERE gstin_folder=? AND health_state!='missing'", (gstin_folder,)).fetchall()
        for stored, artifact_id, digest in baseline:
            if stored not in incoming and not Path(decode_file_path_from_storage(root, stored, gstin_folder=gstin_folder)[0]).exists():
                con.execute("""UPDATE download_availability_files SET health_state='missing', deleted_at=?, group_complete=0
                    WHERE file_path=? AND artifact_id=? AND sha256=?""", (_now(), stored, artifact_id, digest))
        if complete_paths is None:
            _refresh_two_b(con, db_path)
        else:
            con.execute("UPDATE download_availability_files SET group_complete=0 WHERE gstin_folder=?", (gstin_folder,))
            con.executemany("UPDATE download_availability_files SET group_complete=1 WHERE file_path=?",
                            ((path,) for path in complete_paths))
        con.execute("""INSERT INTO download_availability_state VALUES ('index_built', '1', ?)
            ON CONFLICT(state_key) DO UPDATE SET state_value='1', updated_at=excluded.updated_at""", (_now(),))
        return _bump_revision(con)


def mark_deleted_paths(db_path: Path, parsed_rows: Iterable[AvailabilityFileRow]) -> str:
    if not Path(db_path).exists():
        return "0"
    payload = list(parsed_rows)
    with client_index_lock(db_path):
        complete = prepare_group_updates(db_path, removed={row.file_path for row in payload})
        with connection(db_path, write=True) as con:
            con.execute("BEGIN IMMEDIATE")
            for row in payload:
                con.execute("""UPDATE download_availability_files SET health_state='missing', deleted_at=?, group_complete=0
                    WHERE file_path=? AND gstin_folder=?""", (_now(), row.file_path, row.gstin_folder))
            apply_group_updates(con, complete)
            return _bump_revision(con)


def mark_missing_for_client_except(db_path: Path, gstin_folder: str, seen_paths: Iterable[str]) -> str:
    visible = set(seen_paths)
    if not Path(db_path).exists():
        return "0"
    with client_index_lock(db_path), connection(db_path, write=True) as con:
        con.execute("BEGIN IMMEDIATE")
        for (path,) in con.execute("SELECT file_path FROM download_availability_files WHERE gstin_folder=?", (gstin_folder,)).fetchall():
            if path not in visible:
                con.execute("UPDATE download_availability_files SET health_state='missing', deleted_at=? WHERE file_path=?", (_now(), path))
        _refresh_two_b(con, db_path)
        return _bump_revision(con)


def mark_missing_source_records(db_path: Path, gstin_folder: str, records: Iterable[SourceFileRecord]) -> str:
    """Repair only missing queried originals; do not scan or create an index."""
    if not Path(db_path).exists():
        return "0"
    root = Path(db_path).resolve().parents[2]
    with client_index_lock(db_path), connection(db_path, write=True) as con:
        con.execute("BEGIN IMMEDIATE")
        groups = set()
        gstr1_groups = set()
        changed = False
        for record in records:
            path = Path(decode_file_path_from_storage(root, record.file_path, gstin_folder=gstin_folder)[0])
            if path.exists():
                continue
            cursor = con.execute("UPDATE download_availability_files SET health_state='missing', deleted_at=? WHERE file_path=? AND gstin_folder=? AND artifact_id=? AND health_state='available'", (_now(), record.file_path, gstin_folder, record.artifact_id))
            changed = changed or cursor.rowcount > 0
            if record.column_key == "GSTR2B_json":
                groups.add((gstin_folder, record.period))
            if record.column_key == 'GSTR1_zip':
                gstr1_groups.add((gstin_folder, record.period))
        if changed:
            _refresh_two_b(con, db_path, groups, gstr1_groups=gstr1_groups)
            return _bump_revision(con)
        return _revision(con)


def bump_revision(db_path: Path) -> str:
    with client_index_lock(db_path), connection(db_path, write=True) as con:
        con.execute("BEGIN IMMEDIATE")
        return _bump_revision(con)


def set_sync_state(db_path: Path, gstin_folder: str, *, in_progress: bool, last_error: str = "") -> None:
    with client_index_lock(db_path), connection(db_path, write=True) as con:
        con.execute("""INSERT INTO download_availability_sync VALUES (?, ?, ?, ?)
            ON CONFLICT(gstin_folder) DO UPDATE SET sync_in_progress=excluded.sync_in_progress,
            last_synced_at=CASE WHEN excluded.last_synced_at IS NULL THEN download_availability_sync.last_synced_at ELSE excluded.last_synced_at END,
            last_error=excluded.last_error""", (gstin_folder, int(in_progress), _now() if not in_progress and not last_error else None, last_error))
