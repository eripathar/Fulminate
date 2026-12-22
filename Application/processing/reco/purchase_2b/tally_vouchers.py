"""Parse Tally GSTR-2A/2B Voucher Register Excel exports into the purchase-register format.

Two-pass approach:
  1. openpyxl (read-only) to locate the header row and extract the preamble date range.
  2. pandas read_excel (skiprows) to load data rows with proper type coercion.

Column mapping (Tally → internal):
  Party GSTIN/UIN  → Supplier GSTIN
  Particulars      → Supplier name
  Doc No.          → Invoice number
  Doc Date         → Invoice Date
  Taxable Amount   → Taxable value
    IGST and CGST    → IGST and CGST (mapped independently when those columns exist)
  SGST/UTGST       → SGST  (both treated as SGST)
  Cess             → Cess
  Invoice Amount   → Invoice Value  (optional)
  Vch No.          → Books S.No.

Document type assignment:
  B2B file  → all rows get "B2B"
  CDN file  → use the supplier's Note Type when available, or the books' Voucher Type
              amounts are magnitudes until the purchase prologue applies the direction
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd
from Application.processing.algo.v2.prologue import PROLOGUE_SOURCE_ROW_COLUMN
from Application.processing.reco.common.register_import import normalize_register_amounts
from Application.processing.source_files.file_access import report_source_lock
from Application.processing.source_files.xlsx_workbook import open_xlsx, xlsx_sheet_names
from pydantic import BaseModel
from .doc_types import OTHER, TALLY_NOTE_TYPE_EVIDENCE, tally_note_type

# ---------------------------------------------------------------------------
# Column name aliases: lower-cased Tally header → internal column name
# ---------------------------------------------------------------------------
_TALLY_COL_MAP: dict[str, str] = {
    "party gstin/uin": "Supplier GSTIN",
    "party gstin": "Supplier GSTIN",
    "gstin/uin": "Supplier GSTIN",
    "particulars": "Supplier name",
    "doc no.": "Invoice number",
    "doc no": "Invoice number",
    "doc. no.": "Invoice number",
    "document no.": "Invoice number",
    "document no": "Invoice number",
    "doc date": "Invoice Date",
    "doc. date": "Invoice Date",
    "document date": "Invoice Date",
    "taxable amount": "Taxable value",
    "taxable value": "Taxable value",
    "igst": "IGST",
    "cgst": "CGST",
    "sgst/utgst": "SGST",
    "sgst": "SGST",
    "utgst": "SGST",
    "cess": "Cess",
    "invoice amount": "Invoice Value",
    "vch no.": "Books S.No.",
    "vch no": "Books S.No.",
    "voucher no.": "Books S.No.",
    # internal helper columns (filtered after use)
    "applicable for reverse charge": "_rc",
    "note type": "_note_type",
    "vch type": "_vch_type",
    "voucher type": "_vch_type",
    # Truncated column names produced by Tally's two-line header.
    # pandas reads only the first header row; the second line ("Date", "Amount",
    # "UTGST", "Reverse Charge") is the continuation that completes each name.
    # The exact partial strings below are what pandas hands us from row 5.
    "doc": "Invoice Date",           # "Doc"            ← "Doc Date"
    "taxable": "Taxable value",      # "Taxable"         ← "Taxable Amount"
    "sgst/": "SGST",                 # "SGST/"           ← "SGST/UTGST"
    "applicable for": "_rc",         # "Applicable for"  ← "Applicable for Reverse Charge"
    "invoice": "Invoice Value",      # "Invoice"         ← "Invoice Amount"
}

# Public field names match the purchase register mapping; helper fields stay Tally-only.
TALLY_MAPPING_FIELDS: dict[str, str] = {
    "Supplier GSTIN": "Supplier GSTIN", "Supplier name": "Supplier name", "Invoice number": "Invoice number",
    "Invoice Date": "Invoice Date", "Taxable value": "Taxable value", "IGST": "IGST", "CGST": "CGST",
    "SGST": "SGST", "Cess": "Cess", "Invoice Value": "Invoice Value", "Books S.No.": "Books S.No.",
    "Note type": "_note_type", "Voucher type": "_vch_type", "Reverse charge": "_rc",
}
TALLY_REQUIRED_FIELDS = ("Supplier GSTIN", "Invoice number", "Invoice Date", "Taxable value")
TALLY_TAX_FIELDS = ("IGST", "CGST", "SGST")
_TALLY_PUBLIC_FIELDS = {internal: public for public, internal in TALLY_MAPPING_FIELDS.items()}

_PREAMBLE_DATE_RE = re.compile(
    r"(\d{1,2})[-/]([A-Za-z]{3})[-/](\d{2,4})\s+to\s+(\d{1,2})[-/]([A-Za-z]{3})[-/](\d{2,4})",
    re.IGNORECASE,
)
_GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b", re.IGNORECASE)

_MONTH_ABBR: dict[str, int] = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


class TallySheetContext(BaseModel):
    periods: List[str]
    registration_gstin: str = ""


# ---------------------------------------------------------------------------
# openpyxl helpers
# ---------------------------------------------------------------------------

def _find_header_row(ws, max_scan: int = 30) -> Optional[int]:
    """Scan rows (1-based) for the Tally column header row.

    Matches a row that contains "party gstin/uin" OR both "date" and "particulars".
    Returns 1-based row index or None.
    """
    max_row = ws.max_row if isinstance(ws.max_row, int) and ws.max_row > 0 else max_scan
    max_col = ws.max_column if isinstance(ws.max_column, int) and ws.max_column > 0 else 50

    rows = ws.iter_rows(max_row=min(max_scan, max_row), max_col=min(max_col, 50), values_only=True)
    for ri, row in enumerate(rows, start=1):
        vals = [str(value or "").strip().lower() for value in row]
        if "party gstin/uin" in vals or "party gstin" in vals:
            return ri
        if "date" in vals and "particulars" in vals:
            return ri
    return None


def _detect_periods(ws, header_row: int) -> List[str]:
    """Scan preamble rows for a date range like '1-Feb-26 to 28-Feb-26'.

    Returns a sorted list of MMYYYY strings covering the detected range.
    Returns [] if no range found.
    """
    if header_row <= 1:
        return []
    max_col = ws.max_column if isinstance(ws.max_column, int) and ws.max_column > 0 else 20

    for row in ws.iter_rows(max_row=header_row - 1, max_col=min(max_col, 20), values_only=True):
        for value in row:
            cell_str = str(value or "").strip()
            m = _PREAMBLE_DATE_RE.search(cell_str)
            if not m:
                continue
            try:
                mn1 = _MONTH_ABBR.get(m.group(2).lower())
                mn2 = _MONTH_ABBR.get(m.group(5).lower())
                y1 = int(m.group(3))
                y2 = int(m.group(6))
                if y1 < 100:
                    y1 += 2000
                if y2 < 100:
                    y2 += 2000
                if not mn1 or not mn2:
                    continue
            except (ValueError, AttributeError):
                continue

            periods: List[str] = []
            yr, mn = y1, mn1
            while (yr * 12 + mn) <= (y2 * 12 + mn2):
                periods.append(f"{mn:02d}{yr}")
                mn += 1
                if mn > 12:
                    mn = 1
                    yr += 1
            return periods

    return []


def _detect_registration_gstin(ws, header_row: int) -> str:
    if header_row <= 1:
        return ""
    max_col = ws.max_column if isinstance(ws.max_column, int) and ws.max_column > 0 else 20
    for row in ws.iter_rows(max_row=header_row - 1, max_col=min(max_col, 20), values_only=True):
        row_text = " ".join(str(value or "").strip() for value in row).strip()
        if not row_text:
            continue
        match = _GSTIN_RE.search(row_text.upper())
        if match:
            return match.group(0).upper()
    return ""


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def get_sheet_names(path: Path) -> List[str]:
    """Return ordered list of sheet names in an Excel workbook."""
    return xlsx_sheet_names(path)


def inspect_tally_sheet(path: Path, sheet_name: str, header_row: Optional[int] = None) -> TallySheetContext:
    with open_xlsx(path) as wb:
        if sheet_name not in wb.sheetnames:
            raise ValueError(f"Sheet '{sheet_name}' not found in {path.name}")
        ws = wb[sheet_name]
        ws.reset_dimensions()
        header_row_1 = _tally_header_row(ws, header_row, sheet_name, path)
        return TallySheetContext(
            periods=_detect_periods(ws, header_row_1),
            registration_gstin=_detect_registration_gstin(ws, header_row_1),
        )


def _tally_header_row(ws, header_row: Optional[int], sheet_name: str, path: Path) -> int:
    if header_row is not None:
        if not 1 <= int(header_row) <= 10_000:
            raise ValueError("Choose a header row from 1 to 10,000.")
        return int(header_row)
    header_row_1 = _find_header_row(ws)
    if header_row_1 is None:
        raise ValueError(
            f"Cannot find header row in sheet '{sheet_name}' of {path.name}. "
            "Expected a row containing 'Party GSTIN/UIN' or 'Date'+'Particulars'. Choose the header row."
        )
    return header_row_1


def _continues_header(ws, header_row: int) -> bool:
    """Tally splits some headers over two rows; a row holding numbers, dates or GSTINs is data."""
    for row in ws.iter_rows(min_row=header_row + 1, max_row=header_row + 1, values_only=True):
        values = [value for value in row if value not in (None, "")]
        return bool(values) and all(
            isinstance(value, str) and not _GSTIN_RE.search(value.upper()) and not re.fullmatch(r"[-\d.,/ ]+", value)
            for value in values
        )
    return False


def _read_tally_frame(path: Path, sheet_name: str, header_row: Optional[int], *, nrows=None) -> Tuple[pd.DataFrame, int, int]:
    """Return the frame, its 1-based header row and its 1-based first data row."""
    with open_xlsx(path) as wb:
        if sheet_name not in wb.sheetnames:
            raise ValueError(f"Sheet '{sheet_name}' not found in {path.name}")
        ws = wb[sheet_name]
        ws.reset_dimensions()
        header_row_1 = _tally_header_row(ws, header_row, sheet_name, path)
        two_rows = _continues_header(ws, header_row_1)
    with report_source_lock(path), path.open("rb") as source:
        df = pd.read_excel(
            source,
            engine="openpyxl",
            sheet_name=sheet_name,
            skiprows=header_row_1 - 1,  # skip preamble + 0-index it
            header=[0, 1] if two_rows else 0,
            dtype=object,
            keep_default_na=False,
            nrows=nrows,
        )
    # Tally splits some headers across two rows, e.g. "Doc" + "Date".
    df.columns = [_merge_tally_header_parts(col) for col in df.columns]
    return df, header_row_1, header_row_1 + (2 if two_rows else 1)


def _tally_targets(columns: List[str], column_mapping: Optional[dict] = None) -> List[Optional[str]]:
    """Return each column's internal name: explicit numbers first, then the known Tally names."""
    targets: List[Optional[str]] = [None] * len(columns)
    for field, value in (column_mapping or {}).items():
        if field not in TALLY_MAPPING_FIELDS:
            raise ValueError(f"Use Tally mapping fields: {', '.join(TALLY_MAPPING_FIELDS)}.")
        if type(value) is not int and not (isinstance(value, str) and value.strip().isdecimal()):
            raise ValueError(f"{field} must use a whole-number column from 1 to {len(columns)}.")
        index = int(value)
        if not 1 <= index <= len(columns):
            raise ValueError(f"{field} must use a column from 1 to {len(columns)}.")
        if targets[index - 1] is not None:
            raise ValueError(f"Column {index} is mapped more than once.")
        targets[index - 1] = TALLY_MAPPING_FIELDS[field]
    taken = {target for target in targets if target}
    for index, column in enumerate(columns):
        internal = _TALLY_COL_MAP.get(str(column).lower())
        if targets[index] is None and internal and internal not in taken:
            targets[index] = internal
            taken.add(internal)
    return targets


def tally_missing_fields(targets: List[Optional[str]]) -> List[str]:
    present = set(targets)
    missing = [field for field in TALLY_REQUIRED_FIELDS if field not in present]
    if not present & set(TALLY_TAX_FIELDS):
        missing.append("IGST, CGST or SGST")
    return missing


def inspect_tally_columns(
    path: Path, sheet_name: str, *, header_row: Optional[int] = None, column_mapping: Optional[dict] = None,
) -> dict:
    """Describe a Tally sheet's columns so a caller can correct the mapping by column number."""
    df, header_row_1, _ = _read_tally_frame(path, sheet_name, header_row, nrows=0)
    columns = list(df.columns)
    targets = _tally_targets(columns, column_mapping)
    return {
        "sheet_name": sheet_name,
        "header_row": header_row_1,
        "headers": [{"column": index, "header": column} for index, column in enumerate(columns, start=1) if column],
        "column_mapping": {_TALLY_PUBLIC_FIELDS[target]: index for index, target in enumerate(targets, start=1) if target},
        "missing_fields": tally_missing_fields(targets),
        "accepted_fields": list(TALLY_MAPPING_FIELDS),
    }


# ---------------------------------------------------------------------------
# Core parser
# ---------------------------------------------------------------------------

def _import_sheet(
    path: Path,
    sheet_name: str,
    *,
    is_cdn: bool,
    ignore_reverse_charge: bool,
    header_row: Optional[int] = None,
    column_mapping: Optional[dict] = None,
    require_columns: bool = False,
) -> Tuple[pd.DataFrame, List[str]]:
    """Read purchase-register rows and periods from one Tally sheet."""
    context = inspect_tally_sheet(path, sheet_name, header_row)
    periods = list(context.periods)
    # --- Pass 2: pandas for data (handles dates/numbers natively) ---
    df, _, first_data_row = _read_tally_frame(path, sheet_name, header_row)

    # Explicit column numbers first, then known Tally names (first match wins per internal name).
    columns = list(df.columns)
    targets = _tally_targets(columns, column_mapping)
    missing = tally_missing_fields(targets)
    if require_columns and missing:
        raise ValueError(f"Map the Tally columns in sheet '{sheet_name}'. Missing: {', '.join(missing)}.")
    rename = {columns[index]: target for index, target in enumerate(targets) if target}
    df.columns = [target or f"_unmapped_{index}" for index, target in enumerate(targets)]
    df[PROLOGUE_SOURCE_ROW_COLUMN] = range(first_data_row, first_data_row + len(df))

    df = _drop_report_rows(df)
    excluded_reverse_charge = False
    if ignore_reverse_charge and "_rc" in df.columns:
        reverse_charge = df["_rc"].astype(str).str.strip().str.lower().eq("yes")
        excluded_reverse_charge = reverse_charge.any()
        df = df[~reverse_charge]
    df = normalize_register_amounts(
        df, {}, from_file=True, source_columns={target: source for source, target in rename.items()},
        amount_source=(path.name, sheet_name),
    )
    identity = df.reindex(columns=["Books S.No.", "Supplier name"]).fillna("").astype(str)
    has_identity = identity.apply(lambda column: column.str.strip().ne("")).any(axis=1)
    amounts = df.reindex(columns=["Taxable value", "Invoice Value"]).fillna(0)
    df = df[has_identity | amounts.ne(0).any(axis=1)].copy()
    if df.empty and not excluded_reverse_charge:
        raise ValueError(f"No data rows found in sheet '{sheet_name}' of {path.name}")

    if is_cdn:
        document_types, notes = [], []
        evidence = df.reindex(columns=["_note_type", "_vch_type", PROLOGUE_SOURCE_ROW_COLUMN])
        for note, voucher, row in evidence.itertuples(index=False, name=None):
            note_type = tally_note_type(note)
            if note_type != OTHER:
                document_types.append(note_type)
                notes.append(f"{TALLY_NOTE_TYPE_EVIDENCE} {note_type.title()}")
                continue
            voucher_type = tally_note_type(voucher)
            if voucher_type == OTHER:
                raise ValueError(
                    f"Tally credit/debit notes row {row}: enter Credit Note or Debit Note in Note Type or Voucher Type."
                )
            document_types.append(voucher_type)
            notes.append(f"Tally CDN type detected from Voucher Type: {voucher_type.title()}")
        df["Document type"] = document_types
        df["Prologue Note"] = notes
    else:
        df["Document type"] = "B2B"

    # Amounts were validated above. Tally CDN uses magnitudes.
    for amt_col in ("Taxable value", "IGST", "CGST", "SGST", "Cess"):
        if amt_col in df.columns:
            s = df[amt_col].astype(float).fillna(0.0)
            df[amt_col] = s.abs() if is_cdn else s
        else:
            df[amt_col] = 0.0

    if "Invoice Value" in df.columns:
        s = df["Invoice Value"].astype(float)
        df["Invoice Value"] = s.abs() if is_cdn else s

    # Text columns: clean to str
    for txt_col in ("Supplier GSTIN", "Supplier name", "Invoice number", "Books S.No."):
        if txt_col in df.columns:
            df[txt_col] = df[txt_col].apply(_clean_text_cell)
        else:
            df[txt_col] = ""

    # Invoice Date: leave as native (datetime/date objects from pandas); _parse_any_date handles both
    if "Invoice Date" not in df.columns:
        df["Invoice Date"] = None

    # Drop internal helper columns
    df = df.drop(columns=[c for c in ("_rc", "_note_type", "_vch_type") if c in df.columns])

    # Retain only purchase-register schema columns
    keep = [
        "Supplier GSTIN", "Supplier name", "Invoice number", "Invoice Date",
        "Document type", "Taxable value", "IGST", "CGST", "SGST", "Cess", "Books S.No.", "Prologue Note", PROLOGUE_SOURCE_ROW_COLUMN,
    ]
    if "Invoice Value" in df.columns:
        keep.append("Invoice Value")

    df = df[[c for c in keep if c in df.columns]].copy()
    df = df.reset_index(drop=True)

    return df, periods


def _merge_tally_header_parts(column: object) -> str:
    if not isinstance(column, tuple):
        return str(column).strip()
    parts: list[str] = []
    for item in column:
        text = str(item or "").strip()
        if not text or text.lower().startswith("unnamed:"):
            continue
        parts.append(text)
    merged = re.sub(r"\s+", " ", " ".join(parts).strip())
    return re.sub(r"\s*/\s*", "/", merged)


def _drop_report_rows(df: pd.DataFrame) -> pd.DataFrame:
    working = df.copy()

    if "Supplier name" in working.columns:
        supplier_name = working["Supplier name"].fillna("").astype(str).str.strip()
        blocked = {"available only in books", "available only in portal", "total", "grand total"}
        working = working[~supplier_name.str.lower().isin(blocked)].copy()

    if "Invoice Date" in working.columns:
        invoice_date = working["Invoice Date"].fillna("").astype(str).str.strip().str.lower()
        working = working[invoice_date != "date"].copy()

    return working


def _clean_text_cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return ""
    if text.endswith(".0"):
        try:
            numeric = float(text)
            if numeric.is_integer():
                return str(int(numeric))
        except Exception:
            pass
    return text


DEFAULT_IGNORE_REVERSE_CHARGE = True

def load_tally_import(
    *,
    b2b_path: Path,
    b2b_sheet: str,
    cdn_path: Optional[Path] = None,
    cdn_sheet: Optional[str] = None,
    ignore_reverse_charge: bool = DEFAULT_IGNORE_REVERSE_CHARGE,
    b2b_header_row: Optional[int] = None,
    b2b_mapping: Optional[dict] = None,
    cdn_header_row: Optional[int] = None,
    cdn_mapping: Optional[dict] = None,
    require_columns: bool = False,
) -> Tuple[pd.DataFrame, List[str], str]:
    """Load B2B and optional CDN Tally Voucher Register files and combine.

    Returns:
        combined_df: Purchase-register rows with note-type evidence for the prologue.
        periods:     Sorted list of detected MMYYYY period strings.
        summary:     Human-readable label e.g. "Tally: 46 B2B + 2 CDN rows".
    """
    b2b_df, b2b_periods = _import_sheet(
        b2b_path, b2b_sheet, is_cdn=False, ignore_reverse_charge=ignore_reverse_charge,
        header_row=b2b_header_row, column_mapping=b2b_mapping, require_columns=require_columns,
    )
    b2b_count = len(b2b_df)
    periods = list(b2b_periods)

    frames = [b2b_df]
    cdn_count = 0

    if cdn_path is not None and not cdn_sheet:
        raise ValueError("The Credit/Debit Notes workbook has no selected sheet. Select the file again.")
    if cdn_path is not None and cdn_sheet:
        cdn_df, cdn_periods = _import_sheet(
            cdn_path, cdn_sheet, is_cdn=True, ignore_reverse_charge=ignore_reverse_charge,
            header_row=cdn_header_row, column_mapping=cdn_mapping, require_columns=require_columns,
        )
        cdn_count = len(cdn_df)
        frames.append(cdn_df)
        for p in cdn_periods:
            if p not in periods:
                periods.append(p)

    combined = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0].copy()
    combined = combined.reset_index(drop=True)

    if cdn_count:
        summary = f"Tally: {b2b_count} B2B + {cdn_count} CDN rows"
    else:
        summary = f"Tally: {b2b_count} B2B rows"

    return combined, sorted(periods), summary
