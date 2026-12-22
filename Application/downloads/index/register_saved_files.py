from __future__ import annotations

from dataclasses import fields
import hashlib
import os
from pathlib import Path
from typing import Mapping, Sequence

from .file_records import AvailabilityFileRow
from .file_locations import availability_db_path, client_folder, encode_file_path_for_storage
from .index_database import client_index_lock
from .read_file_details import parse_availability_path
from .update_index import replace_client_rows, upsert_file_rows, mark_deleted_paths

INDEX_FAILURE_CODE = "INDEX_UPDATE_FAILED_AFTER_SAVE"
INDEX_FAILURE_MESSAGE = "Files were saved, but the file index was not updated. Select this client in Downloads and use Rescan files. Do not download those files again."
HASH_CHUNK_BYTES = 1024 * 1024


class CommittedPathsMissing(ValueError):
    """A successful item did not report the file paths needed by the index."""


class _ScanConflict(ValueError):
    pass


def validate_committed_paths(
    download_root: Path, paths: Sequence[Path],
    item_results: Mapping[str, Mapping[str, object]], stats: Mapping[str, int] | None,
) -> None:
    counts = stats or {}
    if not paths and (counts.get("downloaded", 0) > 0 or counts.get("overwritten", 0) > 0):
        raise CommittedPathsMissing("Committed file paths were not provided.")
    saved_items = set()
    for path in paths:
        details = parse_availability_path(path, download_root)
        if details is not None:
            saved_items.add((details.period, details.column_key))
    for item in item_results.values():
        if item.get("status") == "success" and (item.get("period"), item.get("column_key")) not in saved_items:
            raise CommittedPathsMissing("A successful download did not provide its committed file paths.")


def file_hash(path: Path) -> str:
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise _ScanConflict("A file changed while being indexed. Retry Rescan files.")
    return digest.hexdigest()


def _file_row(path: Path, root: Path, *, source: str = "filesystem", deleted: bool = False, strict: bool = False,
              preparation_progress=None, preparation_action: str = ""):
    details = parse_availability_path(path, root)
    if details is None:
        return None
    values = {field.name: getattr(details, field.name) for field in fields(details) if field.name != "file_path"}
    digest = ""
    if not deleted:
        from Application.processing.source_files.read_files import read_source_bytes, content_hash, file_stamp
        from Application.processing.source_files.validate_files import validate_source_file
        before = file_stamp(path)
        is_sysgen = details.column_key == "GSTR3B_sysgen_pdf"
        if is_sysgen:
            from Application.processing.parsers.sysgen_record import MAX_SNAPSHOT_BYTES, SourceSnapshot
            content = None if before[0] > MAX_SNAPSHOT_BYTES else SourceSnapshot.read(path).content
        else:
            content = read_source_bytes(path, fresh=True)
        try:
            from Application.processing.parsers.sysgen_preparation import PreparationUnavailable
            if content is None:
                raise ValueError("The PDF exceeds the supported preparation size.")
            validated = validate_source_file(path, details.return_type, folder=details.gstin_folder,
                period="" if details.return_type == "GSTR1" and path.suffix.lower() in {".json", ".zip"} else details.period,
                content=content, sysgen_action=(preparation_action or source) if is_sysgen else "",
                preparation_progress=preparation_progress)
            digest = validated.sha256
            if validated.period:
                from Application.business_rules.period_rules import period_to_fy
                if period_to_fy(validated.period) != details.fy:
                    raise ValueError("The original belongs to another financial year.")
                values["period"] = validated.period
        except PreparationUnavailable:
            if preparation_progress:
                preparation_progress("failed")
            # The original was saved. Preserve an existing index and retry
            # the scan when preparation is available.
            raise
        except (ValueError, OSError, KeyError, TypeError):
            if preparation_progress and details.column_key == "GSTR3B_sysgen_pdf":
                preparation_progress("failed")
            if strict:
                raise ValueError("A saved GST file failed content validation. The original was retained.") from None
            if not details.period and is_sysgen:
                return None
            digest = file_hash(path) if content is None else content_hash(content)
            values["health_state"] = "corrupt"
        if before != file_stamp(path):
            raise _ScanConflict("A file changed while being indexed. Retry Rescan files.")
    if not deleted and path.stat().st_size != details.file_size_bytes:
        raise _ScanConflict("A file changed while being indexed. Retry Rescan files.")
    return AvailabilityFileRow(
        **values, file_path=encode_file_path_for_storage(root, path),
        file_name=path.name, sha256=digest, source=source,
    )


def _iter_client_files(client_root: Path) -> list[Path]:
    if not client_root.is_dir():
        raise ValueError("The client folder is unavailable. Restore access before rescanning.")
    paths = []
    def fail(_error):
        raise ValueError("The client folder could not be fully read. The previous index was preserved.")
    for directory, folders, names in os.walk(client_root, onerror=fail, followlinks=False):
        current = Path(directory)
        if current == client_root:
            folders[:] = [name for name in folders if name in {"Raw_Returns", "Ledgers", "Imports"} or (len(name) == 7 and name[4] == "-" and name[:4].isdigit())]
        if current == client_root / "Imports":
            folders[:] = [name for name in folders if name == "Outward_Reco"]
        folders[:] = [name for name in folders if not name.startswith(".")]
        for name in folders:
            if not (current / name).resolve().is_relative_to(client_root.resolve()):
                fail(None)
        paths.extend(current / name for name in names)
    return paths


def sync_client_paths(download_root: Path, gstin_folder: str, *, rebuild_index: bool = False,
                      preparation_progress=None) -> str:
    from Application.processing.source_files.read_files import file_stamp
    from .scan_generation import index_generation, install_replacement, stage_replacement
    from .scan_groups import prepare_group_completeness

    root = Path(download_root).resolve()
    client = client_folder(root, gstin_folder)
    db_path = availability_db_path(root, gstin_folder)
    lock = client_index_lock(db_path)
    for _ in range(3):
        with lock:
            generation = index_generation(db_path, root, gstin_folder, rebuild=rebuild_index)
        inventory = set(_iter_client_files(client))
        rows = []
        stamps = {}
        sysgen_hashes = {}
        staged = None
        try:
            for path in sorted(inventory):
                stamp = file_stamp(path)
                row = _file_row(path, root, preparation_action="rebuild" if rebuild_index else "rescan",
                                preparation_progress=preparation_progress)
                if row is not None:
                    rows.append(row)
                    stamps[path] = stamp
                    if row.column_key == "GSTR3B_sysgen_pdf":
                        sysgen_hashes[path] = row.sha256
            complete = prepare_group_completeness(root, rows)
            if generation[0] == "damaged":
                staged, revision = stage_replacement(db_path, root, gstin_folder, rows, complete)
            if inventory != set(_iter_client_files(client)):
                continue
            if any(file_hash(path) != digest for path, digest in sysgen_hashes.items()):
                continue
            with lock:
                if generation != index_generation(db_path, root, gstin_folder, rebuild=rebuild_index):
                    continue
                if any(file_stamp(path) != stamp for path, stamp in stamps.items()):
                    continue
                if staged is not None:
                    install_replacement(db_path, staged)
                    return revision
                return replace_client_rows(db_path, gstin_folder, rows, complete_paths=complete)
        except (FileNotFoundError, _ScanConflict):
            continue
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
    raise ValueError("Files changed during Rescan. The previous index was preserved. Retry Rescan files.")


def register_saved_files(download_root: Path, gstin_folder: str, paths: Sequence[Path], *, source: str = "download",
                         expected_items: set[tuple[str, str]] | None = None, preparation_progress=None) -> str:
    from Application.processing.source_files.read_files import file_stamp

    root = Path(download_root).resolve()
    client = client_folder(root, gstin_folder)
    db_path = availability_db_path(root, gstin_folder)
    rows = []
    stamps = {}
    sysgen_hashes = {}
    for path in paths:
        candidate = Path(path).resolve()
        if not candidate.is_relative_to(client) or not candidate.is_file():
            raise ValueError("A saved file is missing or belongs to another client.")
        stamps[candidate] = file_stamp(candidate)
        row = _file_row(candidate, root, source=source, strict=True, preparation_progress=preparation_progress)
        if row is None or row.gstin_folder != gstin_folder:
            raise ValueError("A saved file is outside a supported original-file location.")
        if expected_items is not None and (row.period, row.column_key) not in expected_items:
            raise ValueError("A saved file does not match the selected return and period.")
        rows.append(row)
        if row.column_key == "GSTR3B_sysgen_pdf":
            sysgen_hashes[candidate] = row.sha256
    if any(file_hash(path) != digest for path, digest in sysgen_hashes.items()):
        raise ValueError("A saved PDF changed during registration. Use Rescan files.")
    with client_index_lock(db_path):
        if any(file_stamp(path) != stamp for path, stamp in stamps.items()):
            raise ValueError("A saved file changed during registration. Use Rescan files.")
        return upsert_file_rows(db_path, rows)


def upsert_event_paths(download_root: Path, paths: Sequence[Path]) -> str:
    revision = "0"
    for path in paths:
        details = parse_availability_path(path, download_root)
        if details is not None:
            revision = register_saved_files(download_root, details.gstin_folder, [path], source="filesystem")
    return revision


def delete_event_paths(download_root: Path, paths: Sequence[Path]) -> str:
    revision = "0"
    for path in paths:
        if Path(path).exists():
            continue  # A delayed deletion hint must not hide a replacement already saved.
        row = _file_row(path, download_root, deleted=True)
        if row is not None:
            db_path = availability_db_path(download_root, row.gstin_folder)
            with client_index_lock(db_path):
                if not Path(path).exists():
                    revision = mark_deleted_paths(db_path, [row])
    return revision
