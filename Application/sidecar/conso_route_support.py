from __future__ import annotations

from pathlib import Path
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from fastapi import HTTPException

from Application.business_rules.period_rules import format_period_label
from Application.business_workflows.settings_workflow import as_bool_setting, load_settings
from Application.business_workflows.business_preferences import business_preference_values
from Application.sidecar.config import resolve_app_root, resolve_download_dir as resolve_runtime_download_dir
from Application.sidecar.folder_open import open_path_in_front
from Application.sidecar.operation_tasks import await_thread

_APP_ROOT = resolve_app_root()
_SETTINGS_FILE = _APP_ROOT / "app_settings.txt"
_LEGACY_SETTINGS_FILE = _APP_ROOT / "app_settings.json"


async def run_conso_stage(job: dict, message: str, operation, *args, **kwargs):
    """Report a real stage before running blocking work outside the request loop."""
    job.setdefault("messages", []).append(message)
    return await await_thread(operation, *args, **kwargs)


def get_gstr2b_source_mode() -> str:
    snapshot = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE)
    return str(snapshot.values.get("gstr2b_data_source", "ask") or "ask").strip().lower() or "ask"


def get_2b_conso_display_settings() -> dict:
    settings = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE).values
    amendment_mode = str(settings.get("2b_conso_amendment_mode", "final") or "final").strip().lower()
    return {
        "include_filed_3b": settings.get("2b_vs_3b_claimed") is True,
        "hide_zero_rows": as_bool_setting(settings, "2b_conso_hide_zero_rows", False),
        "hide_cess_column": as_bool_setting(settings, "2b_conso_hide_cess_column", False),
        "amendment_mode": amendment_mode if amendment_mode in {"final", "differential", "raw"} else "final",
        "include_first_row_subtotals": as_bool_setting(settings, "conso_include_first_row_subtotals", True),
        "include_type_slicer": as_bool_setting(settings, "2b_conso_include_type_slicer", False),
        "hide_empty_amendment_columns": as_bool_setting(settings, "2b_conso_hide_empty_amendment_columns", True),
    }


def get_conso_export_settings() -> dict:
    settings = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE).values
    preferences = business_preference_values(settings)
    return {
        "include_first_row_subtotals": as_bool_setting(settings, "conso_include_first_row_subtotals", True),
        "gstr1_zero_rows": preferences["gstr1_conso_zero_rows"],
        "gstr1_zero_columns": preferences["gstr1_conso_zero_columns"],
    }


def get_gstr1_conso_validation_mode() -> str:
    settings = load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE).values
    mode = str(settings.get("gstr1_conso_validation_mode", "live_formulas") or "live_formulas").strip().lower()
    return mode if mode in {"live_formulas", "calculated_export"} else "live_formulas"


def normalize_periods(periods: Sequence[str]) -> List[str]:
    out: List[str] = []
    for period in periods:
        token = str(period or "").strip()
        if len(token) != 6 or not token.isdigit() or not 1 <= int(token[:2]) <= 12:
            raise HTTPException(status_code=400, detail=f"Invalid period token: {period}")
        out.append(token)
    if not out:
        raise HTTPException(status_code=400, detail="At least one period is required.")
    return sorted(dict.fromkeys(out), key=lambda value: (int(value[2:]), int(value[:2])))


def normalize_return_type(return_type: str) -> str:
    value = str(return_type or "").strip().upper()
    if value not in {"GSTR1", "GSTR2B", "GSTR3B"}:
        raise HTTPException(status_code=400, detail=f"Unsupported Conso return type: {return_type}")
    return value


def resolve_download_dir(raw: object) -> Path:
    try:
        return resolve_runtime_download_dir(raw, app_root=_APP_ROOT, reject_relative=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def find_missing_validation_periods(
    *, download_dir: Path, gstin_folder: str, periods: List[str], progress_callback=None, sysgen_records=None
) -> Dict[str, List[str]]:
    from Application.processing.exporters.returns.shared import find_gstr2b_json_sets
    from Application.processing.conso.sysgen_preflight import preflight_sysgen

    files_3b = preflight_sysgen(download_dir, gstin_folder, periods, progress_callback) if sysgen_records is None else sysgen_records
    files_2b = find_gstr2b_json_sets(download_dir, gstin_folder, periods, complete_only=True)
    out: Dict[str, List[str]] = {}
    missing_3b = [period for period in periods if period not in files_3b
                  or files_3b[period].preparation_status == "identity_mismatch"]
    missing_2b = [period for period in periods if period not in files_2b]
    if progress_callback:
        for period in missing_3b:
            progress_callback(f"{datetime.strptime(period, '%m%Y').strftime('%b %Y')} file missing")
    if missing_3b:
        out["GSTR3B SysGen PDF"] = missing_3b
    if missing_2b:
        out["GSTR2B JSON"] = missing_2b
    return out


def find_missing_export_periods(
    *, download_dir: Path, gstin_folder: str, periods: List[str], return_types: List[str]
) -> Dict[str, List[str]]:
    from Application.processing.exporters.returns.shared import find_gstr2b_json_sets, find_json_files, find_pdf_files

    labels = {"GSTR1": "GSTR1 ZIP", "GSTR2B": "GSTR2B JSON", "GSTR3B": "GSTR3B JSON"}
    out: Dict[str, List[str]] = {}
    for return_type in return_types:
        remaining = periods
        if return_type == "GSTR3B":
            # Match the exporter's source order: filed PDFs first, then JSON.
            pdfs = find_pdf_files(download_dir, gstin_folder, periods, return_type, filed_only=True)
            remaining = [period for period in periods if period not in pdfs]
            if not remaining:
                continue
        files = (
            find_gstr2b_json_sets(download_dir, gstin_folder, remaining, complete_only=True)
            if return_type == "GSTR2B"
            else find_json_files(download_dir, gstin_folder, remaining, return_type)
        )
        missing = [period for period in remaining if period not in files]
        if missing:
            out[labels[return_type]] = missing
    return out


def read_2b_conso_warnings(created_file: Path) -> List[Dict[str, str]]:
    """Read the export's existing diagnostics without exposing source references."""
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(created_file, read_only=True, data_only=True)
        try:
            if "2B_Diagnostics" not in workbook.sheetnames:
                return []
            rows = workbook["2B_Diagnostics"].iter_rows(values_only=True)
            columns = {str(value): index for index, value in enumerate(next(rows, ())) if value}
            warnings = []
            for row in rows:
                period = str(row[columns["Period"]] or "")
                section = str(row[columns["Section"]] or "")
                code = str(row[columns["Code"]] or "")
                if code == "parse_error":
                    message = "GSTR 2B data for this period could not be parsed and was excluded. This output is incomplete."
                elif code == "unsupported_nonempty_section" and section.lower().startswith("docrejdata."):
                    message = "A rejected GSTR 2B section was excluded."
                elif code == "unsupported_nonempty_section":
                    message = "An unsupported GSTR 2B section was excluded."
                else:
                    message = "Some GSTR 2B data needs attention."
                warning = {"period": period, "message": message}
                if warning not in warnings:
                    warnings.append(warning)
            return warnings
        finally:
            workbook.close()
    except Exception:
        return [{"period": "", "message": "Warning details could not be read. Check the workbook."}]


def summarize_2b_conso_validation(created_file: Path) -> Optional[Dict[str, Any]]:
    try:
        from openpyxl import load_workbook
        from Application.processing.exporters.returns.gstr2b_validation_sheet import summarize_validation_values

        workbook = load_workbook(created_file, data_only=True, read_only=True)
        try:
            rows = workbook["2B_Validation"].values
            header = next(rows)
            start = header.index("Difference")
            fields = [f"diff_{str(tax).lower()}" for tax in next(rows)[start:]]
            return summarize_validation_values(
                {"month": row[0], "particulars": row[1], "diff_cess": 0, **dict(zip(fields, row[start:]))}
                for row in rows
            )
        finally:
            workbook.close()
    except Exception:
        return None


def build_validation_period_summary(
    periods: Sequence[str],
    *,
    mismatch_periods: Sequence[str] = (),
    missing_by_source: Optional[Dict[str, Sequence[str]]] = None,
    review_periods: Sequence[str] = (),
) -> Dict[str, Any]:
    """Build the shared period result used by every Conso completion dialog."""
    ordered_periods = list(dict.fromkeys(str(period) for period in periods if str(period).strip()))
    mismatch_values = {str(period).strip() for period in mismatch_periods if str(period).strip()}
    mismatch_set = {
        period for period in ordered_periods
        if period in mismatch_values or format_period_label(period) in mismatch_values
    }
    normalized_missing = {
        str(label): list(dict.fromkeys(str(period) for period in source_periods if str(period).strip()))
        for label, source_periods in (missing_by_source or {}).items()
        if source_periods
    }
    missing_set = {
        period
        for source_periods in normalized_missing.values()
        for period in source_periods
    }
    review_set = set(review_periods)
    return {
        "match_periods": [
            period for period in ordered_periods
            if period not in mismatch_set and period not in missing_set and period not in review_set
        ],
        "mismatch_periods": [period for period in ordered_periods if period in mismatch_set],
        "missing_by_source": normalized_missing,
        **({"review_periods": [period for period in ordered_periods if period in review_set]} if review_set else {}),
    }


def open_output_folder(target: Path) -> str:
    try:
        open_path_in_front(target)
        return ""
    except Exception as exc:
        return str(exc)
