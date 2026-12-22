from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Iterable

from Application.processing.ingestion.gstr2b_files import is_complete_gstr2b_json_set
from Application.processing.ingestion.periods import extract_period_from_name


def existing_artifact_is_valid(
    artifact: str,
    period: str,
    paths: Iterable[str],
    *,
    client_root: Path,
) -> bool:
    candidates = _safe_paths(paths, client_root)
    if not candidates:
        return False
    if artifact in {"purchase_reco", "annual_8a_reco", "return_consolidation"}:
        try:
            return all(path.suffix.lower() == ".xlsx" and _valid_xlsx(path) for path in candidates)
        except (OSError, ValueError, zipfile.BadZipFile):
            return False
    if any(_filename_has_wrong_period(path, period) for path in candidates):
        return False
    try:
        if artifact == "gstr2b_json":
            return is_complete_gstr2b_json_set(candidates, expected_period=period)
        if artifact.endswith("_json"):
            return all(_valid_json(path, period) for path in candidates)
        if artifact == "gstr1_zip":
            return _valid_gstr1_set(candidates, period, client_root)
        if artifact.endswith("_pdf"):
            return all(_valid_pdf(path) for path in candidates)
        if artifact == "gstr2b_excel":
            return all(_valid_xlsx(path) for path in candidates)
        if artifact in {"ecl", "ecrl", "ecrr"}:
            return all(_valid_csv(path) for path in candidates)
    except (OSError, ValueError, json.JSONDecodeError, zipfile.BadZipFile):
        return False
    return False


def _safe_paths(values: Iterable[str], client_root: Path) -> list[Path]:
    root = client_root.resolve()
    result: list[Path] = []
    for value in values:
        path = Path(str(value or "")).expanduser()
        if not path.is_file():
            return []
        resolved = path.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            return []
        if resolved.stat().st_size <= 0:
            return []
        result.append(resolved)
    return result


def _filename_has_wrong_period(path: Path, expected_period: str) -> bool:
    embedded = extract_period_from_name(path.name)
    return bool(embedded and embedded != expected_period)


def _valid_json(path: Path, expected_period: str) -> bool:
    with path.open("r", encoding="utf-8-sig") as handle:
        payload = json.load(handle)
    if not isinstance(payload, (dict, list)):
        return False
    if isinstance(payload, dict):
        period = str(
            payload.get("rtnprd")
            or payload.get("returnPeriod")
            or payload.get("period")
            or ""
        ).strip()
        if period and period != expected_period:
            return False
    return True


def _valid_gstr1_zip(path: Path) -> bool:
    if not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as archive:
        return archive.testzip() is None and any(
            name.lower().endswith(".json") for name in archive.namelist()
        )


def _valid_gstr1_set(paths: list[Path], period: str, client_root: Path) -> bool:
    from Application.processing.source_files.gstr1_sets import preferred_set, load_set
    from Application.processing.clients.folders import extract_gstin_from_folder
    chosen = preferred_set(paths)
    if not chosen:
        return False
    load_set(chosen, gstin=extract_gstin_from_folder(client_root.name) or '', period=period)
    return True


def _valid_pdf(path: Path) -> bool:
    with path.open("rb") as handle:
        head = handle.read(5)
        handle.seek(max(0, path.stat().st_size - 1024))
        tail = handle.read()
    return head == b"%PDF-" and b"%%EOF" in tail


def _valid_xlsx(path: Path) -> bool:
    if not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        return archive.testzip() is None and {
            "[Content_Types].xml",
            "xl/workbook.xml",
        }.issubset(names)


def _valid_csv(path: Path) -> bool:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        first_line = handle.readline().strip()
    return bool(first_line and "," in first_line)
