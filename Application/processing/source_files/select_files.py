"""Select validated raw GST originals through the client catalog, with scoped recovery."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from Application.business_rules.period_rules import period_to_fy
from Application.downloads.index.file_locations import (
    availability_db_path,
    client_folder,
    decode_file_path_from_storage,
)
from Application.downloads.index.file_records import IndexUnavailableError
from Application.downloads.index.find_files import find_source_records
from Application.downloads.index.source_locations import source_folders, source_location, import_period
from Application.processing.ingestion.periods import extract_period_from_name
from Application.processing.parsers.sysgen_record import is_sysgen_filename
from Application.processing.ingestion.gstr2b_files import (
    describe_gstr2b_json_set, inspect_gstr2b_json_payload, pick_preferred_gstr2b_json,
)
from .read_files import INDEX_WARNING, MAX_SOURCE_BYTES, MAX_READ_ATTEMPTS, read_source_set, warn_index
from .validate_files import ValidatedFile, validate_source_file


@dataclass
class SelectedFiles:
    files: dict[str, list[Path]] = field(default_factory=dict)
    validated: dict[Path, ValidatedFile] = field(default_factory=dict)
    revision: str = "0"
    warnings: list[str] = field(default_factory=list)


def _columns(kind: str, file_format: str, sysgen_only: bool) -> list[str]:
    if kind in {"EWB", "EINV", "ECL", "ECRL", "ECRR"}:
        return [kind]
    if kind == "GSTR1" and file_format in {"json", "zip"}:
        return ["GSTR1_zip"]
    if kind == "GSTR3B" and file_format == "pdf":
        return ["GSTR3B_sysgen_pdf"] if sysgen_only else ["GSTR3B_pdf", "GSTR3B_sysgen_pdf"]
    return [f"{kind}_{file_format}"]


def _supported(path: Path, kind: str, file_format: str, sysgen_only: bool) -> bool:
    extensions = {
        "json": {".json", ".zip"} if kind == "GSTR1" else {".json"},
        "zip": {".zip"}, "pdf": {".pdf"}, "excel": {".xlsx"},
        "csv": {".csv"}, "all": {".csv", ".xlsx", ".xls", ".zip", ".tar", ".gz"},
    }
    if path.suffix.lower() not in extensions.get(file_format, set()):
        return False
    return not sysgen_only or is_sysgen_filename(path)


def _discover(root: Path, folder: str, fys: list[str], kind: str, file_format: str, sysgen_only: bool) -> list[Path]:
    paths = set()
    client = client_folder(root, folder)
    for fy in fys:
        for directory in source_folders(root, folder, fy, kind):
            if not directory.is_dir() or not directory.resolve().is_relative_to(client):
                continue
            candidates = list(directory.iterdir())
            if kind == "GSTR2B" and (directory / "raw").is_dir():
                candidates.extend((directory / "raw").rglob("*.json"))
            elif kind in {"EWB", "EINV"}:
                candidates = directory.rglob("*")
            for path in candidates:
                try:
                    location = source_location(path, root)
                except ValueError:
                    continue
                if path.is_file() and _supported(path, kind, file_format, sysgen_only) and location == (folder, fy, kind):
                    paths.add(path.resolve())
    return sorted(paths)


def _choose(files: list[ValidatedFile], kind: str, period: str, complete_only: bool) -> list[Path]:
    if kind == 'GSTR1' and files and files[0].path.suffix.lower() in {'.zip', '.json'}:
        from .gstr1_sets import preferred_set
        return preferred_set([file.path for file in files])
    if kind in {"EWB", "EINV"}:
        return sorted(file.path for file in files)
    if kind == "GSTR2B" and any(file.payload is not None for file in files):
        entries = []
        for file in files:
            entry = inspect_gstr2b_json_payload(file.payload, filename=file.path.name)
            entry["path"] = str(file.path)
            entries.append(entry)
        full = [file.path for file, entry in zip(files, entries) if entry["classification"] == "full" and not entry["is_split_name"]]
        if full:
            chosen = pick_preferred_gstr2b_json(full, period=period)
            return [chosen] if chosen else []
        description = describe_gstr2b_json_set(entries, expected_period=period)
        return [file.path for file in files] if description["complete"] or not complete_only else []
    return [max(files, key=lambda file: (
        file.sysgen is not None and file.sysgen.has_4a5_net,
        file.sysgen is not None, file.preparation_status != "identity_mismatch",
        file.path.stat().st_mtime_ns, str(file.path).lower(),
    )).path] if files else []


def find_indexed_coverage(
    root: Path, folder: str, periods: list[str], kind: str, file_format: str,
    *, sysgen_only: bool = False, complete_only: bool = True,
) -> set[str]:
    """Return indexed periods whose current bytes still match their catalog hash.

    This intentionally avoids parsing source payloads. Coverage callers use the
    result to limit filesystem discovery and full validation to only missing or
    changed periods; processing still uses ``select_files`` below.
    """
    root = Path(root).resolve()
    client = client_folder(root, folder)
    kind = kind.upper()
    requested = {str(period).strip() for period in periods if str(period).strip()}
    if not requested:
        return set()
    fys = sorted({period_to_fy(period) for period in requested})
    try:
        records, _revision = find_source_records(
            availability_db_path(root, folder), folder=folder, fys=fys,
            periods=sorted(requested), columns=_columns(kind, file_format, sysgen_only),
        )
    except IndexUnavailableError:
        return set()

    grouped: dict[str, list] = {}
    verified: dict[str, list] = {}
    from Application.downloads.index.register_saved_files import file_hash

    for record in records:
        if record.period not in requested:
            continue
        grouped.setdefault(record.period, []).append(record)
        try:
            file_name, _legacy = decode_file_path_from_storage(root, record.file_path, gstin_folder=folder)
            path = Path(file_name)
            location = source_location(path, root)
            if (
                path.is_file()
                and path.is_relative_to(client)
                and _supported(path, kind, file_format, sysgen_only)
                and location == (folder, period_to_fy(record.period), kind)
                and file_hash(path) == record.sha256
            ):
                verified.setdefault(record.period, []).append(record)
        except (OSError, ValueError):
            continue

    available = set()
    for period, candidates in grouped.items():
        valid = verified.get(period, [])
        if kind == 'GSTR1' and file_format in {'json', 'zip'}:
            from .gstr1_sets import preferred_set
            valid_paths = [Path(decode_file_path_from_storage(root, record.file_path, gstin_folder=folder)[0]) for record in valid]
            if preferred_set(valid_paths):
                available.add(period)
        elif kind == "GSTR2B":
            if complete_only and (not all(record.group_complete for record in candidates) or len(valid) != len(candidates)):
                continue
            if valid:
                available.add(period)
        elif valid:
            available.add(period)
    return available


def select_files(
    root: Path, folder: str, periods: list[str], kind: str, file_format: str,
    *, sysgen_only: bool = False, complete_only: bool = True, fy: str = "",
    register: bool = True, progress_callback=None,
    sysgen_lookup_only: bool = False,
    filed_only: bool = False,
) -> SelectedFiles:
    root = Path(root).resolve()
    client = client_folder(root, folder)
    kind = kind.upper()
    fys = sorted({period_to_fy(period) for period in periods} | ({fy} if fy else set()))
    requested = set(periods)
    result = SelectedFiles()
    records = []
    index_failed = False
    try:
        records, result.revision = find_source_records(availability_db_path(root, folder), folder=folder, fys=fys, periods=periods, columns=_columns(kind, file_format, sysgen_only))
    except IndexUnavailableError:
        index_failed = True
    indexed = {}
    missing_records = []
    for record in records:
        path = (root / record.file_path).resolve()
        if not path.is_relative_to(client):
            index_failed = True
            continue
        try:
            supported_location = source_location(path, root)
        except ValueError:
            supported_location = None
        if not supported_location or supported_location[0] != folder or supported_location[1] not in fys or supported_location[2] != kind:
            index_failed = True
            continue
        if path.is_file() and _supported(path, kind, file_format, sysgen_only):
            indexed[path] = record
        elif not path.exists():
            missing_records.append(record)

    if register and missing_records:
        try:
            from Application.downloads.index.update_index import mark_missing_source_records
            result.revision = mark_missing_source_records(availability_db_path(root, folder), folder, missing_records)
        except (IndexUnavailableError, ValueError, OSError):
            index_failed = True

    def inspect(paths: list[Path]) -> dict[str, list[ValidatedFile]]:
        grouped: dict[str, list[ValidatedFile]] = {}
        # Filter obvious unrelated periods before reading contents.
        paths = [path for path in paths if
                 (not filed_only or not _supported(path, kind, "pdf", True)) and
                 (kind in {"EWB", "EINV", "GSTR1"} or not extract_period_from_name(path.name)
                  or extract_period_from_name(path.name) in requested)]
        for attempt in range(MAX_READ_ATTEMPTS):
            paths = [path for path in paths if path.is_file() and path.stat().st_size <= MAX_SOURCE_BYTES]
            try:
                content = {} if sysgen_lookup_only else read_source_set(paths)
                break
            except FileNotFoundError:
                if attempt + 1 == MAX_READ_ATTEMPTS:
                    raise ValueError("Source files changed while being selected. Wait for saving to finish and retry.") from None
        for path in paths:
            if sysgen_lookup_only and path in result.validated:
                file = result.validated[path]
                grouped.setdefault(file.period, []).append(file)
                continue
            label = ""
            try:
                if kind in {"ECL", "ECRL", "ECRR"}:
                    from Application.ledgers.shared.file_discovery import period_from_ledger_filename
                    expected = period_from_ledger_filename(path.name, "ECrL" if kind == "ECRL" else kind) or ""
                elif kind == "GSTR1":
                    expected = ""  # Existing GSTR1 selection uses validated content metadata.
                else:
                    expected = import_period(path, root) or extract_period_from_name(path.name) or ""
                    if sysgen_lookup_only and not expected and path in indexed:
                        expected = indexed[path].period
                if progress_callback and kind == "GSTR3B" and file_format == "pdf" and sysgen_only:
                    label = datetime.strptime(expected, "%m%Y").strftime("%b %Y") if expected in requested else "GSTR 3B"
                    progress_callback(f"Checking {label} file...")
                snapshot = content.get(path)
                if sysgen_lookup_only:
                    from .read_files import read_source_bytes
                    snapshot = read_source_bytes(path, fresh=True)
                file = validate_source_file(path, kind, folder=folder, period=expected, content=snapshot,
                                            sysgen_lookup_only=sysgen_lookup_only)
            except (ValueError, OSError, KeyError, TypeError):
                if label:
                    progress_callback(f"{label} file could not be checked")
                continue
            if file.period not in requested and kind not in {"EWB", "EINV"}:
                continue
            if label:
                progress_callback(f"{label} checked")
            result.validated[path] = file
            grouped.setdefault(file.period if kind not in {"EWB", "EINV"} else "", []).append(file)
        return grouped

    grouped = inspect(list(indexed))
    result.files = {period: chosen for period, files in grouped.items() if (chosen := _choose(files, kind, period, complete_only))}
    missing = requested - result.files.keys()
    if sysgen_lookup_only:
        missing.update(period for period, paths in result.files.items()
                       if not (facts := result.validated[paths[0]].sysgen) or not facts.has_4a5_net)
    changed = any(path not in result.validated or result.validated[path].sha256 != record.sha256 for path, record in indexed.items())
    if missing or changed or kind in {"EWB", "EINV"} and not result.files:
        recovery_periods = missing | {record.period for path, record in indexed.items() if path not in result.validated or result.validated[path].sha256 != record.sha256}
        recovery_fys = sorted({period_to_fy(period) for period in recovery_periods if period} | ({fy} if fy else set()))
        paths = sorted(set(indexed) | set(_discover(root, folder, recovery_fys, kind, file_format, sysgen_only)))
        grouped = inspect(paths)
        result.files = {period: chosen for period, files in grouped.items() if (chosen := _choose(files, kind, period, complete_only))}
    saved_paths = [path for paths in result.files.values() for path in paths if path not in indexed or result.validated[path].sha256 != indexed[path].sha256]
    if register and saved_paths:
        try:
            from Application.downloads.index.register_saved_files import register_saved_files
            result.revision = register_saved_files(root, folder, saved_paths, source="filesystem")
        except (IndexUnavailableError, ValueError, OSError):
            index_failed = True
    if index_failed:
        result.warnings.append(INDEX_WARNING)
        warn_index(progress_callback)
    return result
