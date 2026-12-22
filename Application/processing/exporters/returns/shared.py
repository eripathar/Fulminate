"""Export merged Excel workbooks from downloaded JSON return data."""



import io

import json

import os

import zipfile

from datetime import datetime

from pathlib import Path

from typing import List, Dict, Optional, Callable, cast, Tuple, Union

import re

from decimal import Decimal, ROUND_HALF_UP

import concurrent.futures



from Application.processing.validation.two_b_vs_three_b import (
    TwoBComponents,

    build_validation_rows,

    extract_2b_all_other_itc_components_from_itcsumm as _v_extract_2b_components,

    extract_sysgen_3b_all_other_itc_breakup as _v_extract_sysgen_breakup,

    round2 as _v_round2,

    THREADS as _DEFAULT_EXPORT_THREADS,

)



import pandas as pd

from loguru import logger

from openpyxl.styles import PatternFill

from openpyxl.styles import Alignment

from openpyxl.utils import get_column_letter



from Application.constants import MONTH_ABBR

from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.ingestion.gstr2b_files import (
    combine_gstr2b_json_set,
    inspect_gstr2b_json_file,
    is_complete_gstr2b_json_set,
    is_gstr2b_portal_split_json_name,
    pick_preferred_gstr2b_json,
    sort_gstr2b_json_paths,
)
from Application.processing.ingestion.periods import extract_period_from_name as _extract_period, period_to_fy
from Application.path_layout import consos_dir, raw_return_type_dir

from Application.processing.parsers import (
    flatten_gstr2b_for_export,

    flatten_gstr3b_for_export,

)

from Application.processing.exporters.returns.gstr1_conso_rows import (
    GSTR1_SHEET_COLUMNS,
    flatten_gstr1_for_conso,
)


# ---------------------------------------------------------------------------

# Column definitions

# ---------------------------------------------------------------------------



GSTR2B_B2B_COLS = [

    "Period", "Supplier_GSTIN", "Trade_Name", "Invoice_No", "Invoice_Date",

    "Invoice_Value", "Place_of_Supply", "Reverse_Charge", "ITC_Available",

    "Taxable_Value", "Rate", "IGST", "CGST", "SGST", "Cess",

]



GSTR2B_CDNR_COLS = [

    "Period", "Supplier_GSTIN", "Trade_Name", "Note_No", "Note_Date",

    "Note_Type", "Note_Value", "Place_of_Supply", "Reverse_Charge",

    "ITC_Available", "Taxable_Value", "Rate", "IGST", "CGST", "SGST", "Cess",

]



GSTR1_B2B_COLS = [

    "Period", "Recipient_GSTIN", "Invoice_No", "Invoice_Date",

    "Invoice_Value", "Place_of_Supply", "Reverse_Charge", "Invoice_Type",

    "Taxable_Value", "Rate", "IGST", "CGST", "SGST", "Cess",

]



GSTR1_CDNR_COLS = [

    "Period", "Recipient_GSTIN", "Note_No", "Note_Date", "Note_Type",

    "Note_Value", "Place_of_Supply", "Reverse_Charge",

    "Taxable_Value", "Rate", "IGST", "CGST", "SGST", "Cess",

]



GSTR1_HSN_COLS = [

    "Period", "HSN_Code", "Description", "UQC", "Quantity",

    "Taxable_Value", "Rate", "IGST", "CGST", "SGST", "Cess",

]



GSTR1_DOC_ISSUE_COLS = [

    "Period", "Doc_Nature", "From_Serial", "To_Serial",

    "Total_Count", "Cancelled_Count", "Net_Issued",

]



GSTR3B_SUMMARY_COLS = [

    "Period",

    "Outward_Taxable_TxVal", "Outward_Taxable_IGST",

    "Outward_Taxable_CGST", "Outward_Taxable_SGST", "Outward_Taxable_Cess",

    "Zero_Rated_TxVal",

    "Nil_Exempt_TxVal",

    "Inward_RevCharge_TxVal", "Inward_RevCharge_IGST",

    "Inward_RevCharge_CGST", "Inward_RevCharge_SGST",

    "NonGST_TxVal",

    "ITC_Net_IGST", "ITC_Net_CGST", "ITC_Net_SGST", "ITC_Net_Cess",

    "Total_Tax_Payable", "Total_Paid_Cash", "Total_Paid_ITC",

]



GSTR2B_CONSO_FRONT_COLS = [
    "Period",
    "source",
    "Supplier GSTIN",
    "Supplier name",
    "Invoice number",
    "Document type",
    "Invoice Date",
    "Taxable value",
    "IGST",
    "CGST",
    "SGST",
    "Cess",
    "Invoice Value",
]

def append_amendment_columns(
    display: pd.DataFrame, two_b_rows: pd.DataFrame, *, hide_empty: bool,
) -> pd.DataFrame:
    display = display.drop(columns=list(GSTR2B_AMENDMENT_COLUMNS), errors="ignore")
    flags = two_b_rows.get("Amendment_Flag", pd.Series(dtype=str))
    sources = two_b_rows.get("type", two_b_rows.get("source", pd.Series(dtype=str)))
    has_amendment = (
        flags.fillna("").astype(str).str.strip().str.upper().eq("Y").any()
        or sources.fillna("").astype(str).str.strip().str.upper().isin({"B2BA", "CDNRA"}).any()
    )
    if hide_empty and not has_amendment:
        return display
    amendments = two_b_rows.reindex(columns=GSTR2B_AMENDMENT_COLUMNS, fill_value="")
    return pd.concat([display, amendments], axis=1)

GSTR2B_AMENDMENT_COLUMNS = (
    "Original document number",
    "Original document date",
    "Amendment_Flag",
    "Amendment_Type",
    "Amendment_Ref_Period",
    "Amendment_Diff_Taxable",
    "Amendment_Diff_IGST",
    "Amendment_Diff_CGST",
    "Amendment_Diff_SGST",
    "Amendment_Diff_Cess",
)


_APP_SETTINGS_PATH = Path(__file__).parent.parent / "app_settings.txt"



def _px_to_excel_width(px: float) -> float:

    # Approximate conversion for Calibri 11 / default Excel rendering.

    return max(8.0, float(px) / 7.0)



def _load_excel_layout_settings() -> Dict[str, float]:

    defaults = {

        "supplier_name_px": 300.0,

        "invoice_number_px": 100.0,

        "invoice_date_px": 100.0,

    }

    try:

        raw = _APP_SETTINGS_PATH.read_text(encoding="utf-8").strip()

        if not raw:

            return defaults

        obj = json.loads(raw)

        if not isinstance(obj, dict):

            return defaults

        out = dict(defaults)

        key_alias = {

            "supplier_name_px": ["excel supplier name px", "excel_supplier_name_px"],

            "invoice_number_px": ["excel invoice number px", "excel_invoice_number_px"],

            "invoice_date_px": ["excel invoice date px", "excel_invoice_date_px"],

        }

        for k in list(defaults.keys()):

            try:

                raw_v = None

                for alias in key_alias.get(k, [f"excel_{k}"]):

                    if alias in obj:

                        raw_v = obj.get(alias)

                        break

                if raw_v is None:

                    raw_v = defaults[k]

                v = float(raw_v)

                if v > 0:

                    out[k] = v

            except Exception:

                pass

        return out

    except Exception:

        return defaults




def _normalized_header(s: str) -> str:

    s = (s or "").strip().lower()

    s = s.replace("_", " ").replace(".", " ")

    s = re.sub(r"\s+", " ", s)

    return s





def _header_matches_any(header: str, patterns: List[str]) -> bool:

    h = _normalized_header(header)

    for p in patterns:

        if p in h:

            return True

    return False





def _apply_standard_header_alignment(ws) -> None:

    for c in range(1, ws.max_column + 1):

        cell = ws.cell(row=1, column=c)

        cell.alignment = Alignment(horizontal="center", vertical="center")





def _autofit_columns(

    ws,

    *,

    fixed_widths: Dict[str, float],

    max_width: float = 60.0,

    apply_layout_overrides: bool = True,

):

    """Apply fixed widths by header name and otherwise auto-size by max string length."""

    layout = _load_excel_layout_settings()

    supplier_w = _px_to_excel_width(layout["supplier_name_px"])

    inv_no_w = _px_to_excel_width(layout["invoice_number_px"])

    inv_dt_w = _px_to_excel_width(layout["invoice_date_px"])



    header_row = 1

    headers: Dict[int, str] = {}

    for col in range(1, ws.max_column + 1):

        v = ws.cell(row=header_row, column=col).value

        headers[col] = "" if v is None else str(v)



    # User-configured global widths (pixels from settings converted to Excel width)

    # can override hardcoded fixed widths unless explicitly disabled.

    effective_fixed = dict(fixed_widths)

    if apply_layout_overrides:

        for col, header in headers.items():

            if _header_matches_any(header, ["supplier name", "trade name"]):

                effective_fixed[header] = supplier_w

            elif _header_matches_any(header, ["invoice number", "invoice no", "inv no"]):

                effective_fixed[header] = inv_no_w

            elif _header_matches_any(header, ["invoice date", "inv dt", "inv date"]):

                effective_fixed[header] = inv_dt_w



    for col, header in headers.items():

        if header in effective_fixed:

            ws.column_dimensions[get_column_letter(col)].width = effective_fixed[header]

            continue



        max_len = len(header)

        for row in range(2, ws.max_row + 1):

            v = ws.cell(row=row, column=col).value

            if v is None:

                continue

            s = str(v)

            if len(s) > max_len:

                max_len = len(s)

        ws.column_dimensions[get_column_letter(col)].width = min(max_width, max(8.0, float(max_len) + 2.0))





def _highlight_validation_matches(ws, *, tolerance: float = 0.01):

    """Light green fill for period blocks whose Total-row Difference is within tolerance.



    New grid layout: data starts at row 3, column 2 = particulars,

    difference columns = 15 (igst), 16 (cgst), 17 (sgst), 18 (cess).

    """

    fill = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")



    COL_MONTH = 1

    COL_PART = 2

    DIFF_COLS = (15, 16, 17, 18)  # diff_igst, diff_cgst, diff_sgst, diff_cess



    def _as_float(v) -> float:

        try:

            if v is None or v == "":

                return 0.0

            return float(str(v).replace(",", ""))

        except Exception:

            return 0.0



    for r in range(3, ws.max_row + 1):

        part = str(ws.cell(row=r, column=COL_PART).value or "").strip().upper()

        if part != "TOTAL":

            continue



        ok = True

        for c in DIFF_COLS:

            if abs(_as_float(ws.cell(row=r, column=c).value)) > tolerance:

                ok = False

                break

        if not ok:

            continue



        # Scan upward to find the first row of this period block

        start = r

        for rr in range(r - 1, 2, -1):  # don't go above row 3 (data start)

            month_val = str(ws.cell(row=rr, column=COL_MONTH).value or "").strip()

            if month_val:

                start = rr

                break



        for rr in range(start, r + 1):

            for cc in range(1, ws.max_column + 1):

                ws.cell(row=rr, column=cc).fill = fill







def _transpose_gstr3b_summary_rows(rows: List[dict]) -> pd.DataFrame:

    """Convert GSTR-3B summary rows into a transposed table.



    Output format:

      - First column: Metric

      - Remaining columns: one column per Period

      - Cell values: metric values for that period

    """

    metrics = [c for c in GSTR3B_SUMMARY_COLS if c != "Period"]

    data = {"Metric": metrics}



    for row in rows:

        period = str(row.get("Period", ""))

        period_col = period if period else "Unknown_Period"

        if period_col in data:

            # Keep column names unique if duplicate periods are encountered

            idx = 2

            while f"{period_col}_{idx}" in data:

                idx += 1

            period_col = f"{period_col}_{idx}"



        data[period_col] = [row.get(metric, 0) for metric in metrics]



    return pd.DataFrame(data)





# ---------------------------------------------------------------------------

# Period sort key  (FY order: Apr first)

# ---------------------------------------------------------------------------



def _period_sort_key(period: str):

    """Sort MMYYYY so Apr comes first within an FY."""

    month = int(period[:2])

    year = int(period[2:])

    fy_year = year if month >= 4 else year - 1

    fy_month = month - 4 if month >= 4 else month + 8  # Apr=0 Ã¢â‚¬Â¦ Mar=11

    return (fy_year, fy_month)





def _filename_fy_tag(periods: List[str]) -> str:

    """Build FY tag for export filename from selected periods."""

    fys = sorted({period_to_fy(p) for p in periods})

    if len(fys) == 1:

        return fys[0]

    return "MULTI"





def _next_export_path(output_dir: Path, return_type: str, fy_tag: str, date_tag: str) -> Path:

    """Return next available export path with space-separated name and numeric suffix."""

    safe_return_type = re.sub(r"\s+", " ", str(return_type or "").replace("_", " ").strip())

    safe_fy_tag = re.sub(r"\s+", " ", str(fy_tag or "").replace("_", " ").strip())

    safe_date_tag = re.sub(r"\s+", " ", str(date_tag or "").replace("_", " ").strip())

    seq = 1

    while True:

        filename = f"{safe_return_type} {safe_fy_tag} {safe_date_tag} {seq:03d}.xlsx".strip()

        candidate = output_dir / filename

        if not candidate.exists():

            return candidate

        seq += 1





# ---------------------------------------------------------------------------

# File discovery

# ---------------------------------------------------------------------------



def find_json_files(base_dir: Path, gstin_folder: str, periods: List[str], return_type: str) -> Dict[str, Path]:
    from Application.processing.source_files.select_files import select_files
    chosen = select_files(base_dir, gstin_folder, periods, return_type, "json")
    return {period: paths[0] for period, paths in chosen.files.items() if paths}


def _iter_gstr2b_json_candidates(folder: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    if not folder.exists():
        return found

    for candidate in folder.iterdir():
        if not candidate.is_file() or candidate.suffix.lower() != ".json":
            continue
        resolved = candidate.resolve()
        if resolved not in seen:
            seen.add(resolved)
            found.append(candidate)

    raw_root = folder / "raw"
    if raw_root.exists():
        for candidate in raw_root.rglob("*.json"):
            if not candidate.is_file():
                continue
            if any(part.startswith(".staging_") for part in candidate.parts):
                continue
            resolved = candidate.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(candidate)

    return found


def find_gstr2b_json_sets(base_dir: Path, gstin_folder: str, periods: List[str], *, complete_only: bool = True) -> Dict[str, List[Path]]:
    from Application.processing.source_files.select_files import select_files
    return select_files(base_dir, gstin_folder, periods, "GSTR2B", "json", complete_only=complete_only).files


def load_gstr2b_json_set(paths: List[Path], *, period: str) -> dict:
    from Application.processing.source_files.read_files import read_source_set
    from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_payload
    contents = read_source_set(paths)
    entries = [inspect_gstr2b_json_payload(json.loads(contents[Path(path).resolve()].decode("utf-8-sig")), filename=path.name) for path in paths]
    return combine_gstr2b_json_set(entries, expected_period=period)


def find_pdf_files(base_dir: Path, gstin_folder: str, periods: List[str], return_type: str, *, sysgen_only: bool = False, filed_only: bool = False, progress_callback=None) -> Dict[str, Path]:
    from Application.processing.source_files.select_files import select_files
    chosen = select_files(base_dir, gstin_folder, periods, return_type, "pdf", sysgen_only=sysgen_only, filed_only=filed_only, progress_callback=progress_callback)
    return {period: paths[0] for period, paths in chosen.files.items() if paths}





# ---------------------------------------------------------------------------

# JSON loaders

# ---------------------------------------------------------------------------



def _load_json(filepath: Path) -> dict:
    from Application.processing.source_files.read_files import load_source_json
    return load_source_json(filepath)





def _load_gstr1_json_from_zip(filepath: Path) -> dict:
    from Application.processing.source_files.gstr1_sets import load_path
    return load_path(filepath)





def _load_gstr1_json_from_zip_bytes(payload: bytes) -> dict:
    from Application.processing.source_files.validate_files import load_gstr1_payload
    return load_gstr1_payload(payload, zipped=True)





# ---------------------------------------------------------------------------

# Column ordering maps

# ---------------------------------------------------------------------------



_COL_MAP = {

    "GSTR2B": {"b2b": GSTR2B_B2B_COLS, "cdnr": GSTR2B_CDNR_COLS},

    "GSTR1": GSTR1_SHEET_COLUMNS,
    "GSTR3B": {"summary": GSTR3B_SUMMARY_COLS},

}



_FLATTEN_FN = {
    "GSTR2B": flatten_gstr2b_for_export,

    "GSTR1": flatten_gstr1_for_conso,
    "GSTR3B": flatten_gstr3b_for_export,

}

apply_standard_header_alignment = _apply_standard_header_alignment
autofit_columns = _autofit_columns
filename_fy_tag = _filename_fy_tag
highlight_validation_matches = _highlight_validation_matches
load_json = _load_json
next_export_path = _next_export_path
period_sort_key = _period_sort_key




# ---------------------------------------------------------------------------

# Main orchestrator

# ---------------------------------------------------------------------------



