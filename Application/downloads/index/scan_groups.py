"""Prepare return-set completeness separately from writing the index."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .file_locations import decode_file_path_from_storage
from .file_records import AvailabilityFileRow
from .index_database import connection

_GROUP_COLUMNS = {"GSTR1_zip", "GSTR2B_json"}
GroupKey = tuple[str, str, str]


def _complete_paths(root: Path, groups: dict[GroupKey, list[tuple[str, str]]], *, verify: bool) -> dict[GroupKey, set[str]]:
    from Application.processing.ingestion.gstr2b_files import is_complete_gstr2b_json_set
    from Application.processing.source_files.gstr1_sets import load_set, preferred_set
    from .register_saved_files import file_hash

    result = {}
    for key, candidates in groups.items():
        folder, period, column = key
        paths = {}
        result[key] = set()
        for stored, digest in candidates:
            path, _ = decode_file_path_from_storage(root, stored, gstin_folder=folder)
            path = Path(path)
            try:
                if not verify or file_hash(path) == digest:
                    paths[path] = stored
            except (OSError, ValueError):
                continue
        try:
            if column == "GSTR1_zip":
                chosen = preferred_set(list(paths))
                if chosen:
                    load_set(chosen, period=period)
                result[key] = {paths[path] for path in chosen}
            elif paths and is_complete_gstr2b_json_set(list(paths), expected_period=period):
                result[key] = set(paths.values())
        except (OSError, ValueError):
            continue
    return result


def prepare_group_completeness(root: Path, rows: list[AvailabilityFileRow]) -> set[str]:
    groups = defaultdict(list)
    for row in rows:
        if row.health_state == "available" and row.column_key in _GROUP_COLUMNS:
            groups[row.gstin_folder, row.period, row.column_key].append((row.file_path, row.sha256))
    return set().union(*_complete_paths(root, groups, verify=False).values())


def prepare_group_updates(db_path: Path, *, incoming: list[AvailabilityFileRow] = (),
                          removed: set[str] = frozenset()) -> dict[GroupKey, set[str]]:
    if not removed and not any(row.column_key in _GROUP_COLUMNS for row in incoming):
        return {}
    incoming_paths = {row.file_path for row in incoming}
    affected = {(row.gstin_folder, row.period, row.column_key) for row in incoming if row.column_key in _GROUP_COLUMNS}
    existing = []
    if db_path.exists():
        with connection(db_path) as con:
            existing = con.execute("""SELECT gstin_folder, period, column_key, file_path, sha256
                FROM download_availability_files WHERE health_state='available' AND column_key IN ('GSTR1_zip', 'GSTR2B_json')""").fetchall()
    affected.update((folder, period, column) for folder, period, column, path, _ in existing
                    if path in incoming_paths or path in removed)
    groups = {key: [] for key in affected}
    for folder, period, column, path, digest in existing:
        key = (folder, period, column)
        if key in groups and path not in incoming_paths and path not in removed:
            groups[key].append((path, digest))
    for row in incoming:
        key = (row.gstin_folder, row.period, row.column_key)
        if key in groups and row.health_state == "available":
            groups[key].append((row.file_path, row.sha256))
    return _complete_paths(db_path.resolve().parents[2], groups, verify=True)


def apply_group_updates(con, complete: dict[GroupKey, set[str]]) -> None:
    for group, paths in complete.items():
        con.execute("UPDATE download_availability_files SET group_complete=0 WHERE gstin_folder=? AND period=? AND column_key=?", group)
        con.executemany("UPDATE download_availability_files SET group_complete=1 WHERE file_path=?", ((path,) for path in paths))
