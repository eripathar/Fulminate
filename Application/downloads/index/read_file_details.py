from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Application.business_rules.period_rules import period_to_fy
from Application.downloads.availability_catalog import CELL_STATE_AVAILABLE, CELL_STATE_CORRUPT, CELL_STATE_MISSING
from Application.ledgers.shared.file_discovery import period_from_ledger_filename
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.ingestion.periods import extract_period_from_name
from Application.processing.parsers.sysgen_record import is_sysgen_filename
from .source_locations import source_location, import_period

SUPPORTED_RETURN_TYPES = {"GSTR1", "GSTR2A", "GSTR2B", "GSTR3B", "GSTR2X", "ECL", "ECRL", "ECRR", "EWB", "EINV"}
LEDGER_RETURN_TYPES_BY_PART = {
    "ECL": "ECL",
    "ECRL": "ECrL",
    "ECRR": "ECRR",
}
LEDGER_COLUMN_KEYS = {
    "ECL": "ECL",
    "ECRL": "ECRL",
    "ECRR": "ECRR",
}


@dataclass(frozen=True)
class ParsedAvailabilityPath:
    file_path: Path
    gstin: str
    gstin_folder: str
    fy: str
    period: str
    column_key: str
    return_type: str
    file_format: str
    file_size_bytes: int
    health_state: str
    is_multipart: bool = False
    part_number: int | None = None
    total_parts: int | None = None


def _infer_return_type(path: Path) -> str:
    parts = {part.upper(): part for part in path.parts}
    for key in SUPPORTED_RETURN_TYPES:
        if key in parts:
            return key
    for key, return_type in LEDGER_RETURN_TYPES_BY_PART.items():
        if key in parts:
            return return_type
    return ""


def _infer_fy(path: Path, period: str) -> str:
    for part in path.parts:
        token = str(part).strip()
        if len(token) == 7 and token[4] == "-" and token[:4].isdigit():
            return token
    return period_to_fy(period)


def _infer_column_key(path: Path, return_type: str) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if return_type in {"EWB", "EINV"}:
        return return_type, suffix.lstrip(".")
    if return_type in LEDGER_COLUMN_KEYS:
        return (LEDGER_COLUMN_KEYS[return_type], "csv")
    if return_type == "GSTR1":
        return ("GSTR1_zip", suffix.lstrip(".")) if suffix in {".zip", ".json"} else ("GSTR1_pdf", "pdf")
    if return_type == "GSTR2A":
        return ("GSTR2A_json", "json")
    if return_type == "GSTR2B":
        return ("GSTR2B_excel", "excel") if suffix in {".xlsx", ".xls"} else ("GSTR2B_json", "json")
    if return_type == "GSTR3B":
        if suffix == ".json":
            return ("GSTR3B_json", "json")
        if is_sysgen_filename(path):
            return ("GSTR3B_sysgen_pdf", "pdf")
        return ("GSTR3B_pdf", "pdf")
    if return_type == "GSTR2X":
        return ("GSTR2X_pdf", "pdf")
    raise ValueError(f"Unsupported return type: {return_type}")


def parse_availability_path(path: Path, download_root: Path) -> ParsedAvailabilityPath | None:
    candidate = Path(path)
    location = source_location(candidate, download_root)
    if location is None:
        return None
    gstin_folder, fy, return_type = location
    if candidate.suffix.lower() not in {".zip", ".pdf", ".json", ".xlsx", ".xls", ".csv", ".tar", ".gz"}:
        return None
    if return_type in LEDGER_COLUMN_KEYS:
        period = period_from_ledger_filename(candidate.name, "ECrL" if return_type == "ECRL" else return_type)
    else:
        period = import_period(candidate, download_root) or extract_period_from_name(candidate.name)
    if not period and candidate.is_file() and candidate.suffix.lower() == ".json":
        from Application.processing.source_files.read_files import load_source_json
        try:
            payload = load_source_json(candidate)
            data = (payload.get("summary") or {}).get("data") or payload.get("data") or payload
            period = str(data.get("rtnprd") or data.get("fp") or data.get("ret_period") or payload.get("period") or "")
        except (ValueError, OSError, AttributeError):
            return None
    column_key, file_format = _infer_column_key(candidate, return_type)
    needs_sysgen_period = column_key == "GSTR3B_sysgen_pdf"
    if not period and not needs_sysgen_period and candidate.is_file() and return_type in {"GSTR1", "GSTR3B"} and candidate.suffix.lower() in {".zip", ".pdf"}:
        from Application.processing.source_files.validate_files import validate_source_file
        try:
            period = validate_source_file(candidate, return_type, folder=gstin_folder).period
        except (ValueError, OSError, AttributeError):
            return None
    # EWB/E-Invoice originals can cover the entire FY: one row, not 12 fake copies.
    if not period and not needs_sysgen_period and return_type not in {"EWB", "EINV"}:
        return None
    period = period or ""
    gstin = extract_gstin_from_folder(gstin_folder)
    from Application.processing.source_files.gstr1_sets import part_details
    multipart = part_details(candidate) if column_key == 'GSTR1_zip' else None
    file_size_bytes = 0
    health_state = CELL_STATE_MISSING
    if candidate.exists():
        file_size_bytes = int(candidate.stat().st_size)
        health_state = CELL_STATE_CORRUPT if file_size_bytes <= 0 else CELL_STATE_AVAILABLE

    return ParsedAvailabilityPath(
        file_path=candidate,
        gstin=gstin,
        gstin_folder=gstin_folder,
        fy=fy,
        period=period,
        column_key=column_key,
        return_type=return_type,
        file_format=file_format,
        file_size_bytes=file_size_bytes,
        health_state=health_state,
        is_multipart=(column_key == "GSTR2B_json" or multipart is not None),
        part_number=multipart[1] if multipart else None,
        total_parts=multipart[2] if multipart else None,
    )


