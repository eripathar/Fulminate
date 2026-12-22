from __future__ import annotations

from pathlib import Path
from typing import Iterable
from dataclasses import replace

from Application.processing.clients.folders import extract_gstin_from_folder
from Application.downloads.availability_store import availability_db_path, read_client_rows
from Application.downloads.index.check_existing_files import existing_files_for_period
from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_file

from .manual_return_identification import review_gstr2b_groups, review_single_file
from .manual_return_review_items import attach_existing_paths, invalid_item, item_sort_key
from .manual_return_review_models import ReturnImportItem, ReturnImportReview


SUPPORTED_SUFFIXES = {".zip", ".json", ".pdf", ".csv"}
_MATRIX_KEYS = {
    "GSTR1 ZIP": "GSTR1_zip",
    "GSTR1 PDF": "GSTR1_pdf",
    "GSTR2B JSON": "GSTR2B_json",
    "GSTR3B JSON": "GSTR3B_json",
    "GSTR3B PDF": "GSTR3B_pdf",
    "GSTR3B SysGen PDF": "GSTR3B_sysgen_pdf",
    "ECL CSV": "ECL",
    "ECrL CSV": "ECRL",
    "ECRR CSV": "ECRR",
}


def review_return_import(
    *,
    base_dir: Path,
    gstin_folder: str,
    source_dir: Path,
    missing: dict[str, Iterable[str]],
    return_type: str = "",
) -> ReturnImportReview:
    source_path = Path(source_dir).expanduser().resolve()
    if not source_path.exists() or not source_path.is_dir():
        raise ValueError("Selected folder was not found")

    expected_gstin = str(extract_gstin_from_folder(gstin_folder) or "").strip().upper()
    if not expected_gstin:
        raise ValueError("The selected client does not have a valid GSTIN folder")

    normalized_missing = {
        str(label): {str(period).strip() for period in periods if str(period).strip()}
        for label, periods in dict(missing or {}).items()
    }
    files = sorted(
        (path for path in source_path.iterdir() if path.is_file()),
        key=lambda path: path.name.lower(),
    )
    supported = [path for path in files if path.suffix.lower() in SUPPORTED_SUFFIXES]
    items: list[ReturnImportItem] = []
    consumed: set[Path] = set()
    items.extend(
        invalid_item(path, f"Unsupported file type: {path.suffix or 'no extension'}")
        for path in files
        if path.suffix.lower() not in SUPPORTED_SUFFIXES
    )

    json_files = [path for path in supported if path.suffix.lower() == ".json"]
    two_b_entries: list[dict] = []
    for path in json_files:
        try:
            info = inspect_gstr2b_json_file(path)
        except Exception:
            continue
        if str(info.get("classification") or "") == "invalid":
            continue
        two_b_entries.append(info)
        consumed.add(path)
    items.extend(
        review_gstr2b_groups(
            entries=two_b_entries,
            base_dir=Path(base_dir),
            gstin_folder=gstin_folder,
            expected_gstin=expected_gstin,
            missing=normalized_missing,
        )
    )

    for path in supported:
        if path in consumed:
            continue
        try:
            item_or_items = review_single_file(
                path=path,
                base_dir=Path(base_dir),
                gstin_folder=gstin_folder,
                expected_gstin=expected_gstin,
                missing=normalized_missing,
            )
        except Exception as exc:
            items.append(invalid_item(path, str(exc)))
            continue
        items.extend(item_or_items)

    existing = _existing_paths_by_label_period(
        read_client_rows(
            availability_db_path(Path(base_dir), gstin_folder),
            Path(base_dir),
            gstin_folder,
        )
    )
    items = [
        attach_existing_paths(
            item,
            sorted(set(existing.get((item.label, item.period), []) + _canonical_existing_paths(item) + [
                str(path) for path in existing_files_for_period(Path(base_dir), gstin_folder, item.period, _MATRIX_KEYS[item.label])
            ])) if item.period and item.label in _MATRIX_KEYS else _canonical_existing_paths(item),
        )
        for item in items
    ]
    if return_type:
        items = _normalize_source_items(items, return_type)
    return ReturnImportReview(
        selected_dir=str(source_path),
        scanned_files=len(files),
        items=sorted(items, key=item_sort_key),
    )


def _normalize_source_items(items: list[ReturnImportItem], return_type: str) -> list[ReturnImportItem]:
    expected = str(return_type or "").strip().upper()
    expected_return = "GSTR1" if expected == "GSTR1_PDF" else expected
    allowed_formats = {
        "GSTR1": {"zip", "json"},
        "GSTR1_PDF": {"pdf"},
        "GSTR2B": {"json"},
        "GSTR3B": {"sysgen_pdf", "pdf", "json"},
    }.get(expected)
    normalized: list[ReturnImportItem] = []
    for item in items:
        wrong_return = bool(item.return_type and item.return_type != expected_return)
        wrong_format = bool(allowed_formats is not None and item.file_format not in allowed_formats)
        if wrong_return or wrong_format:
            normalized.append(replace(
                item,
                status="invalid",
                selectable=False,
                selected_by_default=False,
                reason=f"This file is not valid for {expected.replace('_', ' ')}",
            ))
        else:
            normalized.append(item)

    seen: set[tuple[str, str]] = set()
    deduplicated: list[ReturnImportItem] = []
    for item in normalized:
        key = (item.period, item.source_sha256)
        if item.selectable and item.period and item.source_sha256 and key in seen:
            deduplicated.append(replace(
                item,
                status="duplicate_incoming",
                selectable=False,
                selected_by_default=False,
                reason="Byte-identical incoming copy skipped",
            ))
            continue
        if item.selectable and item.period and item.source_sha256:
            seen.add(key)
        deduplicated.append(item)

    if expected != "GSTR1":
        return deduplicated
    latest_by_period: dict[str, ReturnImportItem] = {}
    for item in deduplicated:
        if not item.selectable or item.return_type != "GSTR1" or not item.period:
            continue
        current = latest_by_period.get(item.period)
        if current is None or Path(item.source_paths[0]).stat().st_mtime > Path(current.source_paths[0]).stat().st_mtime:
            latest_by_period[item.period] = item
    return [
        replace(
            item,
            status="superseded_incoming",
            selectable=False,
            selected_by_default=False,
            reason="A newer incoming GSTR-1 file is available for this period",
        )
        if item.selectable and item.return_type == "GSTR1" and item.period and latest_by_period.get(item.period) is not item
        else item
        for item in deduplicated
    ]


def _existing_paths_by_label_period(rows: list[tuple]) -> dict[tuple[str, str], list[str]]:
    found: dict[tuple[str, str], list[str]] = {}
    labels_by_key = {key: label for label, key in _MATRIX_KEYS.items()}
    for row in rows:
        path = str(row[0] or "")
        period = str(row[4] or "")
        label = labels_by_key.get(str(row[5] or ""))
        if path and period and label:
            found.setdefault((label, period), []).append(path)
    return found


def _canonical_existing_paths(item: ReturnImportItem) -> list[str]:
    if item.return_type not in {"GSTR1", "GSTR2B"} or not item.destination_path or not item.period:
        return []
    folder = Path(item.destination_path).parent
    if not folder.exists():
        return []
    found: list[str] = []
    for path in folder.iterdir():
        if not path.is_file() or path.suffix.lower() not in ({".zip", ".json"} if item.return_type == "GSTR1" else {".json"}):
            continue
        try:
            if item.return_type == "GSTR1":
                from Application.processing.reco.common.gstr1_files import validate_gstr1_file

                period = str(validate_gstr1_file(path).period or "")
            else:
                period = str(inspect_gstr2b_json_file(path).get("period") or "")
        except Exception:
            from Application.processing.ingestion.periods import extract_period_from_name

            period = str(extract_period_from_name(path.name) or "")
        if period == item.period:
            found.append(str(path))
    return found


__all__ = ["ReturnImportItem", "ReturnImportReview", "review_return_import"]
