"""Derive GSTR-1 set completeness from original files and catalog hashes."""
from pathlib import Path

from Application.processing.source_files.gstr1_sets import preferred_set, load_set


def refresh_groups(con, root: Path, groups: set[tuple[str, str]] | None = None) -> None:
    from .file_locations import decode_file_path_from_storage
    from .register_saved_files import file_hash

    if groups is None:
        groups = con.execute("SELECT DISTINCT gstin_folder, period FROM download_availability_files WHERE column_key='GSTR1_zip'").fetchall()
    for folder, period in groups:
        rows = con.execute("SELECT file_path, sha256 FROM download_availability_files WHERE gstin_folder=? AND period=? AND column_key='GSTR1_zip' AND health_state='available'", (folder, period)).fetchall()
        valid = []
        for stored, digest in rows:
            path = Path(decode_file_path_from_storage(root, stored, gstin_folder=folder)[0])
            try:
                if path.is_file() and file_hash(path) == digest:
                    valid.append(path)
            except (OSError, ValueError):
                continue
        chosen = preferred_set(valid)
        try:
            if chosen:
                load_set(chosen, period=period)
        except (ValueError, OSError):
            chosen = []
        selected = {path.resolve() for path in chosen}
        con.execute("UPDATE download_availability_files SET group_complete=0 WHERE gstin_folder=? AND period=? AND column_key='GSTR1_zip'", (folder, period))
        for stored, _ in rows:
            path = Path(decode_file_path_from_storage(root, stored, gstin_folder=folder)[0])
            if path.resolve() in selected:
                con.execute("UPDATE download_availability_files SET group_complete=1 WHERE file_path=?", (stored,))
