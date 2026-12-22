"""Capture and replace an availability index generation safely."""
from __future__ import annotations

from pathlib import Path
import shutil

from .file_records import IndexUnavailableError, StaleAvailabilityIndexError, new_file_id
from .find_files import _read_client_snapshot, _revision
from .index_database import connection, exclusive_replacement
from .update_index import replace_client_rows


def index_generation(path: Path, root: Path, folder: str, *, rebuild: bool = False) -> tuple[str, str, int, int]:
    try:
        stamp = path.stat()
    except FileNotFoundError:
        return "", "", 0, 0
    try:
        with connection(path) as con:
            con.execute("BEGIN")
            if rebuild and con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise IndexUnavailableError("The file index needs rebuilding.", rebuild_required=True)
            if rebuild:
                _read_client_snapshot(con, root, folder)
            row = con.execute("SELECT state_value FROM download_availability_state WHERE state_key='instance'").fetchone()
            return row[0] if row else "legacy", _revision(con), stamp.st_dev, stamp.st_ino
    except (IndexUnavailableError, StaleAvailabilityIndexError) as exc:
        if not rebuild or isinstance(exc, IndexUnavailableError) and not exc.rebuild_required:
            raise
        return "damaged", str(stamp.st_mtime_ns), stamp.st_dev, stamp.st_ino


def stage_replacement(path: Path, root: Path, folder: str, rows: list, complete_paths: set[str]) -> tuple[Path, str]:
    staged = path.with_name(f".index-rebuild-{new_file_id()}.sqlite3")
    try:
        revision = replace_client_rows(staged, folder, rows, complete_paths=complete_paths)
        with connection(staged) as con:
            con.execute("BEGIN")
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("The replacement index did not pass validation.")
            _read_client_snapshot(con, root, folder)
        return staged, revision
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def install_replacement(path: Path, staged: Path) -> None:
    # Never replace a database while a journal may still belong to it. A
    # failed Windows replace leaves the active index and the copy recoverable.
    with exclusive_replacement(path):
        if any(path.with_name(path.name + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
            raise ValueError("The damaged index has pending SQLite recovery files. Close other Fulminate sessions before retrying.")
        recovery = path.with_name(f"{path.stem}.before_explicit_rebuild_{new_file_id()}{path.suffix}")
        shutil.copy2(path, recovery)
        staged.replace(path)
