from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .file_locations import client_folder, decode_file_path_from_storage
from .file_records import ClientIndexSnapshot, IndexUnavailableError, SourceFileRecord
from .index_database import connection

FILE_COLUMNS = """file_path, gstin, gstin_folder, fy, period, column_key, return_type,
    file_format, file_name, file_size_bytes, health_state, is_multipart, part_number,
    total_parts, last_seen_at, deleted_at, artifact_id, sha256, group_complete"""


def _revision(con) -> str:
    row = con.execute("SELECT state_value FROM download_availability_state WHERE state_key='revision'").fetchone()
    value = str(row[0]) if row else "0"
    if not value.isdigit():
        raise IndexUnavailableError("The file index has an invalid revision. Use Rebuild index.", rebuild_required=True)
    return value


def _sync_state(con, folder: str) -> tuple[bool, datetime | None, str]:
    row = con.execute("SELECT sync_in_progress, last_synced_at, last_error FROM download_availability_sync WHERE gstin_folder=?", (folder,)).fetchone()
    try:
        return (bool(row[0]), datetime.fromisoformat(row[1]) if row[1] else None, str(row[2] or "")) if row else (False, None, "")
    except (TypeError, ValueError) as exc:
        raise IndexUnavailableError("The file index contains invalid metadata. Use Rebuild index.", rebuild_required=True) from exc


def read_client_snapshot(db_path: Path, download_root: Path, gstin_folder: str) -> ClientIndexSnapshot:
    if not Path(db_path).exists():
        return ClientIndexSnapshot([], "0", (False, None, ""))
    with connection(db_path) as con:
        con.execute("BEGIN")
        return _read_client_snapshot(con, download_root, gstin_folder)


def _read_client_snapshot(con, download_root: Path, gstin_folder: str) -> ClientIndexSnapshot:
    rows = con.execute(f"SELECT {FILE_COLUMNS} FROM download_availability_files WHERE gstin_folder=? ORDER BY fy DESC, period DESC, column_key, file_name, file_path", (gstin_folder,)).fetchall()
    normalized = []
    for row in rows:
        file_path, _ = decode_file_path_from_storage(download_root, row[0], gstin_folder=gstin_folder)
        values = list(row)
        values[0] = file_path
        values[11] = bool(values[11])
        try:
            for index in (14, 15):
                values[index] = datetime.fromisoformat(values[index]) if values[index] else None
        except (TypeError, ValueError) as exc:
            raise IndexUnavailableError("The file index contains invalid metadata. Use Rebuild index.", rebuild_required=True) from exc
        normalized.append(tuple(values))
    built = con.execute("SELECT state_value FROM download_availability_state WHERE state_key='index_built'").fetchone()
    return ClientIndexSnapshot(normalized, _revision(con), _sync_state(con, gstin_folder), bool(built and built[0] == "1"))


def read_client_rows(db_path: Path, download_root: Path, gstin_folder: str):
    return read_client_snapshot(db_path, download_root, gstin_folder).rows


def get_client_index_state(db_path: Path, download_root: Path, gstin_folder: str) -> str:
    snapshot = read_client_snapshot(db_path, download_root, gstin_folder)
    return client_index_state(snapshot, download_root, gstin_folder)


def client_index_state(snapshot: ClientIndexSnapshot, download_root: Path, gstin_folder: str) -> str:
    if snapshot.full_scan_complete:
        return "ready"
    if snapshot.rows:
        return "partial"
    try:
        if next(client_folder(download_root, gstin_folder).iterdir(), None) is None:
            return "empty"
    except FileNotFoundError:
        return "empty"
    except OSError:
        pass
    return "not_built"


def find_source_records(db_path: Path, *, folder: str, fys: list[str], periods: list[str], columns: list[str]) -> tuple[list[SourceFileRecord], str]:
    """One narrow snapshot; callers safely resolve only selected candidate paths."""
    if not Path(db_path).exists() or not fys or not columns:
        return [], "0"
    fy_marks = ",".join("?" for _ in fys)
    period_marks = ",".join("?" for _ in periods) or "NULL"
    column_marks = ",".join("?" for _ in columns)
    with connection(db_path) as con:
        con.execute("BEGIN")
        rows = con.execute(f"""SELECT file_path, period, column_key, artifact_id, sha256,
            file_size_bytes, group_complete FROM download_availability_files
            WHERE gstin_folder=? AND fy IN ({fy_marks})
            AND (period IN ({period_marks}) OR period='')
            AND column_key IN ({column_marks}) AND health_state='available'""",
            (folder, *fys, *periods, *columns)).fetchall()
        return [SourceFileRecord(*row) for row in rows], _revision(con)


def get_revision(db_path: Path) -> str:
    if not Path(db_path).exists():
        return "0"
    with connection(db_path) as con:
        return _revision(con)


def get_sync_state(db_path: Path, gstin_folder: str):
    if not Path(db_path).exists():
        return False, None, ""
    with connection(db_path) as con:
        return _sync_state(con, gstin_folder)
