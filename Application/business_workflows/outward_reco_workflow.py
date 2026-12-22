"""Canonical outward source setup, selection and templates for all interfaces."""
from __future__ import annotations
import hashlib
from pathlib import Path
from typing import Any
from pydantic import BaseModel, Field
from Application.processing.source_files.read_files import raw_file_run, read_source_bytes
from Application.business_workflows.processing_launch_workflow import build_books_reco_period_rows_by_kind
from Application.business_workflows.settings_workflow import load_settings
from Application.path_layout import imports_dir
from Application.business_workflows.private_destinations import checked_destination
from Application.processing.ingestion.discovery import detect_fy_folders
from Application.processing.reco.common.two_way_reco_settings import get_two_way_reco_setup_payload
from Application.processing.clients.folders import extract_gstin_from_folder
_EWB_ALLOWED_UPLOAD_SUFFIXES = {".csv", ".xls", ".xlsx", ".zip"}


def _parse_ewaybill_portal_file(path: Path):
    from Application.processing.parsers.parser_ewaybill_portal import parse_ewaybill_portal_file

    return parse_ewaybill_portal_file(path)


def _validate_gstr1_file(path: Path):
    from Application.processing.reco.common.gstr1_files import validate_gstr1_file

    return validate_gstr1_file(path)


class OutwardSourceFile(BaseModel):
    path: str
    file_name: str
    sha256: str
    detected: bool = False
    gstin: str = ""
    period: str = ""
    source_type: str = ""
    detected_source_kind: str = ""


class OutwardSetupResponse(BaseModel):
    fy_options: list[str] = Field(default_factory=list)
    default_fy: str = ""
    period_rows: list[dict[str, Any]] = Field(default_factory=list)
    gst_portal_ewb: list[OutwardSourceFile] = Field(default_factory=list)
    ewaybill_portal_ewb: list[OutwardSourceFile] = Field(default_factory=list)
    einvoice: list[OutwardSourceFile] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)
    file_choices: list[dict[str, Any]] = Field(default_factory=list)


class OutwardFileResponse(BaseModel):
    file: OutwardSourceFile | None = None
    duplicate: bool = False
    notice: str = ""
    needs_month: bool = False
    suggested_period: str = ""
    sampled_dates: int = 0
    mixed_months: bool = False
    warnings: list[str] = Field(default_factory=list)


class OutwardTemplateResponse(BaseModel):
    stored_path: str
    file_name: str



@raw_file_run
def setup_outward(download_dir: Path, gstin_folder: str, app_root: Path, fy: str = "") -> OutwardSetupResponse:
    fy_options = list(dict.fromkeys(detect_fy_folders(download_dir, gstin_folder)))
    selected_fy = fy if fy in fy_options else (fy_options[-1] if fy_options else "")
    settings = get_two_way_reco_setup_payload(dict(load_settings(app_root / "app_settings.txt", app_root / "app_settings.json").values), "outward_vs_ewb_einv")
    return OutwardSetupResponse(fy_options=fy_options, default_fy=selected_fy,
        period_rows=build_books_reco_period_rows_by_kind(download_dir=download_dir, gstin_folder=gstin_folder,
            fy_options=[selected_fy] if selected_fy else [], reco_kind="sales_vs_gstr1"),
        settings=settings, **_discover_sources(download_dir, gstin_folder, selected_fy))

@raw_file_run
def select_outward_source(path: Path, kind: str, expected_gstin: str, existing_hashes: list[str]) -> OutwardFileResponse:
    metadata = _validate_source_file(path, kind, expected_gstin=expected_gstin)
    from Application.processing.source_files.validate_files import validate_source_file
    validate_source_file(path, kind, folder=expected_gstin)
    digest = _sha256(path)
    if digest in set(existing_hashes):
        return OutwardFileResponse(duplicate=True, notice=f"{path.name} was already selected and was not added again.")
    return OutwardFileResponse(file=_file_record(path, digest=digest, metadata=metadata, source_type=kind))

@raw_file_run
def inspect_outward_source(path: Path, kind: str, expected_gstin: str, existing_hashes: list[str], period: str = "") -> OutwardFileResponse:
    if kind in {"ewb", "einv"} and not period:
        from Application.processing.source_files.validate_files import validate_source_file
        from Application.processing.source_files.import_month import suggest_import_month
        validate_source_file(path, kind, folder=expected_gstin)
        suggestion, sampled, mixed = suggest_import_month(path, kind)
        return OutwardFileResponse(needs_month=True, suggested_period=suggestion, sampled_dates=sampled, mixed_months=mixed)
    result = select_outward_source(path, kind, expected_gstin, existing_hashes)
    if result.file and period:
        from Application.processing.source_files.validate_files import validate_source_file
        validate_source_file(path, kind, folder=expected_gstin, period=period)
        result.file.period = period
    return result

def create_outward_template(download_dir: Path, gstin_folder: str) -> Path:
    from Application.processing.reco.gstr1_ewb_einv.template import generate_ewb_import_template
    if not gstin_folder:
        raise ValueError("gstin_folder is required")
    target_dir = checked_destination(download_dir, imports_dir(download_dir, gstin_folder))
    target_dir.mkdir(parents=True, exist_ok=True)
    return generate_ewb_import_template(checked_destination(download_dir, _next_available_path(target_dir, "EWB_Import_Template.xlsx")))


def _discover_sources(base_dir: Path, gstin_folder: str, fy: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "gst_portal_ewb": [],
        "ewaybill_portal_ewb": [],
        "einvoice": [],
        "file_choices": [],
    }
    if not fy:
        return result
    from Application.processing.source_files.select_files import select_files
    from Application.processing.ingestion.periods import get_fy_periods
    periods = get_fy_periods(fy)
    ewb = select_files(base_dir, gstin_folder, periods, "EWB", "all", fy=fy, register=False)
    for path in ewb.files.get("", []):
        record = _file_record(path, detected=True, metadata={"period": ewb.validated[path].period})
        try:
            _parse_ewaybill_portal_file(path)
        except ValueError:
            result["gst_portal_ewb"].append(record)
        else:
            result["ewaybill_portal_ewb"].append(record)
    einv = select_files(base_dir, gstin_folder, periods, "EINV", "all", fy=fy, register=False)
    result["einvoice"] = [_file_record(path, detected=True, metadata={"period": einv.validated[path].period}) for path in einv.files.get("", [])]
    from Application.processing.source_files.outward_files import overlapping_files
    for name, kind, selection in (("gst_portal_ewb", "EWB", ewb), ("ewaybill_portal_ewb", "EWB", ewb), ("einvoice", "EINV", einv)):
        choices = overlapping_files([Path(file.path) for file in result[name]], kind, {path: file.period for path, file in selection.validated.items()})
        result["file_choices"].extend({**choice, "source": name} for choice in choices)
    return result


def _validate_source_file(path: Path, kind: str, *, expected_gstin: str = "") -> dict[str, str]:
    if not path.is_file():
        raise ValueError(f"File does not exist: {path}")
    if kind == "gstr1":
        allowed = {".zip", ".json"}
    else:
        allowed = {".xls", ".xlsx"} if kind == "einv" else _EWB_ALLOWED_UPLOAD_SUFFIXES
    if path.suffix.lower() not in allowed:
        raise ValueError(f"Unsupported file type for {kind}: {path.suffix}")
    if kind == "ewb":
        return {"detected_source_kind": _detect_ewb_source_kind(path)}
    if kind != "gstr1":
        return {}
    metadata = _validate_gstr1_file(path)
    file_gstin = str(metadata.gstin or "").strip().upper()
    selected_gstin = extract_gstin_from_folder(expected_gstin) or expected_gstin
    if selected_gstin and file_gstin != selected_gstin:
        raise ValueError("The source contents belong to another client.")
    return {"gstin": file_gstin, "period": str(metadata.period or "").strip()}


def _detect_ewb_source_kind(path: Path) -> str:
    try:
        _parse_ewaybill_portal_file(path)
    except Exception:
        return "gst_portal"
    return "ewaybill_portal"


def _file_record(
    path: Path,
    *,
    digest: str = "",
    detected: bool = False,
    metadata: dict[str, str] | None = None,
    source_type: str = "",
) -> OutwardSourceFile:
    details = metadata or {}
    return OutwardSourceFile(
        path=str(path.resolve()),
        file_name=path.name,
        sha256=digest or _sha256(path),
        detected=detected,
        gstin=details.get("gstin", ""),
        period=details.get("period", ""),
        source_type=source_type,
        detected_source_kind=details.get("detected_source_kind", ""),
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(read_source_bytes(path)).hexdigest()


def _next_available_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        candidate = directory / f"{Path(filename).stem}_{index:03d}{Path(filename).suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Could not allocate a filename for {filename}")


def import_outward_source(download_dir: Path, gstin_folder: str, kind: str, file_name: str, content: bytes, existing_hashes: str = "", expected_gstin: str = "", period: str = "") -> OutwardFileResponse:
    import tempfile
    import re
    from datetime import datetime
    from Application.downloads.index.file_locations import client_folder
    if not file_name or Path(file_name).name != file_name or any(char in file_name for char in "/\\:"):
        raise ValueError("Choose a valid source filename.")
    client_folder(download_dir, gstin_folder)
    if kind in {"ewb", "einv"} and not period:
        with tempfile.TemporaryDirectory(prefix="gst-import-month-") as temporary:
            probe = Path(temporary) / file_name
            probe.write_bytes(content)
            return inspect_outward_source(probe, kind, gstin_folder, [item for item in existing_hashes.split(",") if item])
    if kind == "gstr1":
        with tempfile.TemporaryDirectory(prefix="gst-import-check-") as temporary:
            probe = Path(temporary) / file_name
            probe.write_bytes(content)
            metadata = _validate_source_file(probe, kind, expected_gstin=expected_gstin or gstin_folder)
            period = str(metadata.get("period") or "")
    if not re.fullmatch(r"(0[1-9]|1[0-2])20\d{2}", period):
        raise ValueError("Select a valid import month.")
    target_dir = imports_dir(download_dir, gstin_folder) / "Outward_Reco" / datetime.now().strftime("%d%m%Y_001") / kind
    if period:
        target_dir /= period
    target_dir = checked_destination(download_dir, target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(content).hexdigest()
    known_hashes = {item for item in existing_hashes.split(",") if item}
    if digest in known_hashes:
        return OutwardFileResponse(duplicate=True, notice=f"{file_name} duplicates an already selected file and was not added.")
    target = checked_destination(download_dir, _next_available_path(target_dir, file_name))
    target.write_bytes(content)
    try:
        metadata = _validate_source_file(target, kind, expected_gstin=expected_gstin or gstin_folder)
        from Application.processing.source_files.validate_files import validate_source_file
        validate_source_file(target, kind, folder=gstin_folder, period=period, content=content)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    warnings = []
    if kind in {"gstr1", "ewb", "einv"}:
        from Application.processing.source_files.validate_files import validate_source_file
        metadata["period"] = period
        from Application.downloads.index.register_saved_files import register_saved_files
        from Application.downloads.index.file_records import IndexUnavailableError
        try:
            register_saved_files(download_dir, gstin_folder, [target], source="import")
        except (IndexUnavailableError, ValueError, OSError):
            from Application.processing.source_files.read_files import INDEX_WARNING
            warnings.append(INDEX_WARNING)
    return OutwardFileResponse(file=_file_record(target, digest=digest, metadata=metadata, source_type=kind), warnings=warnings)
