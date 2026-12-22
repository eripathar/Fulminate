from __future__ import annotations

from typing import Dict, List, Optional, Tuple, Any

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.worksheet.worksheet import Worksheet

from Application.processing.reco.shared import (
    STATUS_DISPLAY,
    STATUS_EWB_BELOW_THRESHOLD,
    STATUS_EWB_DISTANCE_EXEMPT,
    STATUS_EWB_GOODS_EXEMPT,
    STATUS_EWB_MATCH,
    STATUS_EWB_MISSING,
    STATUS_EWB_NA,
    STATUS_EWB_STATE_EXEMPT,
    STATUS_EWB_VALUE_MISMATCH,
    STATUS_EWB_VOLUNTARY,
    STATUS_FUZZY,
    STATUS_IN_EINV_ONLY,
    STATUS_IN_EWB_ONLY,
    STATUS_IN_G1_ONLY,
    STATUS_MATCH,
    STATUS_MINOR_MISMATCH,
    STATUS_MISMATCH,
    STATUS_ORDER,
    fmt_date,
    round2,
    to_text,
)

# Hex strings — kept as named constants so they are easy to change centrally
_HEX_GREEN   = "E9F7EF"   # match, ewb_match
_HEX_SAFFRON = "FFF2CC"   # fuzzy, ewb_voluntary, ewb_below_threshold
_HEX_ORANGE  = "FCE5CD"   # minor_mismatch, ewb_value_mismatch
_HEX_GREY    = "E2E3E5"   # mismatch
_HEX_RED     = "F8D7DA"   # ewb_missing, in_g1_only
_HEX_BLUE    = "D1ECF1"   # in_ewb_only, in_einv_only
_HEX_TEAL    = "D4EFDF"   # ewb_goods_exempt, ewb_state_exempt, ewb_distance_exempt
_HEX_LTGREY  = "F8F9FA"   # ewb_na


def _pf(hex_colour: str) -> PatternFill:
    """Convenience: create a solid PatternFill from a hex colour string."""
    return PatternFill("solid", fgColor=hex_colour)


# Master status → fill mapping (also drives Summary row shading)
STATUS_FILLS: Dict[str, PatternFill] = {
    STATUS_MATCH:              _pf(_HEX_GREEN),
    STATUS_EWB_MATCH:          _pf(_HEX_GREEN),
    STATUS_FUZZY:              _pf(_HEX_SAFFRON),
    STATUS_EWB_VOLUNTARY:      _pf(_HEX_SAFFRON),
    STATUS_EWB_BELOW_THRESHOLD:_pf(_HEX_SAFFRON),
    STATUS_MINOR_MISMATCH:     _pf(_HEX_ORANGE),
    STATUS_EWB_VALUE_MISMATCH: _pf(_HEX_ORANGE),
    STATUS_MISMATCH:           _pf(_HEX_GREY),
    STATUS_EWB_MISSING:        _pf(_HEX_RED),
    STATUS_IN_G1_ONLY:         _pf(_HEX_RED),
    STATUS_IN_EWB_ONLY:        _pf(_HEX_BLUE),
    STATUS_IN_EINV_ONLY:       _pf(_HEX_BLUE),
    STATUS_EWB_GOODS_EXEMPT:   _pf(_HEX_TEAL),
    STATUS_EWB_STATE_EXEMPT:   _pf(_HEX_TEAL),
    STATUS_EWB_DISTANCE_EXEMPT:_pf(_HEX_TEAL),
    STATUS_EWB_NA:             _pf(_HEX_LTGREY),
}

# Header style used for every table title row in the Summary sheet
_HEADER_FONT  = Font(bold=True, color="FFFFFF")
_HEADER_FILL  = _pf("2F5496")   # Dark navy — strong contrast, same as existing export.py headers
_SUBHDR_FONT  = Font(bold=True)
_SUBHDR_FILL  = _pf("D9E1F2")   # Light blue-grey for sub-header rows

# Bold font reused for totals rows
_TOTAL_FONT = Font(bold=True)


# ===========================================================================
# SECTION 2: G1 section ordering and groupings
# ===========================================================================
#
# Controls the order sections appear in G1 summary table and EINV table.
# ---------------------------------------------------------------------------

_G1_SECTION_ORDER: List[str] = [
    "B2B", "B2BA",
    "B2CL", "B2CLA",
    "CDNR", "CDNRA",
    "CDNUR", "CDNURA",
    "EXP", "EXPA",
    "HSN",
    "AT", "ATA",
    "B2CS", "B2CSA",
    "NIL",
    "DOC", "DOC_ISSUE",
]

# EInv sections that should appear in the EInv breakdown table
_EINV_SECTION_ORDER: List[str] = ["B2B", "B2BA", "CDNR", "CDNRA"]

# EWB high-level bucket display labels
# (maps reco_utils EWB Status values → summary row label)
_EWB_BUCKET_LABELS: Dict[str, str] = {
    STATUS_EWB_MATCH:           "EWB Generated & Matched",
    STATUS_EWB_VOLUNTARY:       "EWB Generated Voluntarily (Below Threshold)",
    STATUS_EWB_BELOW_THRESHOLD: "EWB Not Required — Below Threshold",
    STATUS_EWB_GOODS_EXEMPT:    "EWB Not Required — Exempt Goods",
    STATUS_EWB_STATE_EXEMPT:    "EWB Not Required — State Exempt",
    STATUS_EWB_DISTANCE_EXEMPT: "EWB Not Required — Short Distance",
    STATUS_EWB_VALUE_MISMATCH:  "EWB Generated — Value Mismatch",
    STATUS_EWB_MISSING:         "EWB Missing (Required but Not Generated)",
    STATUS_EWB_NA:              "EWB Not Applicable (Section N/A)",
    STATUS_IN_EWB_ONLY:         "EWB Orphan (No Matching G1 Row)",
}

# EWB bucket display order in the summary table
_EWB_BUCKET_ORDER: List[str] = [
    STATUS_EWB_MATCH,
    STATUS_EWB_VOLUNTARY,
    STATUS_EWB_BELOW_THRESHOLD,
    STATUS_EWB_GOODS_EXEMPT,
    STATUS_EWB_STATE_EXEMPT,
    STATUS_EWB_DISTANCE_EXEMPT,
    STATUS_EWB_VALUE_MISMATCH,
    STATUS_EWB_MISSING,
    STATUS_EWB_NA,
    STATUS_IN_EWB_ONLY,
]

# Match analysis bucket labels (uses "Status" column — overall reco status)
_MATCH_BUCKET_LABELS: Dict[str, str] = {
    STATUS_MATCH:              "Full Match (G1 + EWB + EInv)",
    STATUS_EWB_MATCH:          "G1 ↔ EWB Matched",
    STATUS_FUZZY:              "Fuzzy Match",
    STATUS_MINOR_MISMATCH:     "Minor Mismatch",
    STATUS_MISMATCH:           "Mismatch",
    STATUS_IN_G1_ONLY:         "In GSTR-1 Only (Missing from EWB & EInv)",
    STATUS_IN_EWB_ONLY:        "In EWB Only (Orphan EWB)",
    STATUS_IN_EINV_ONLY:       "In E-Invoice Only (Orphan EInv)",
}

_MATCH_BUCKET_ORDER: List[str] = [
    STATUS_MATCH,
    STATUS_EWB_MATCH,
    STATUS_FUZZY,
    STATUS_MINOR_MISMATCH,
    STATUS_MISMATCH,
    STATUS_IN_G1_ONLY,
    STATUS_IN_EWB_ONLY,
    STATUS_IN_EINV_ONLY,
]

# EInv sub-status breakdown labels per row in the EInv section table
_EINV_STATUS_LABELS: Dict[str, str] = {
    "valid":           "Valid IRN",
    "cancelled":       "Cancelled IRN",
    "autopop_ok":      "Auto-Populated to GSTR-1",
    "autopop_pending": "Autopop Pending",
    "autopop_failed":  "Autopop Failed / Not Initiated",
}


# ===========================================================================
# SECTION 3: Low-level openpyxl helpers
# ===========================================================================

def _write_row(
    ws: Worksheet,
    row_num: int,
    values: List[Any],
    *,
    font: Optional[Font] = None,
    fill: Optional[PatternFill] = None,
    alignment: Optional[Alignment] = None,
    number_format: Optional[str] = None,
) -> None:
    """Write a list of values to a worksheet row, with optional styling.

    Styling is applied to every cell in the row.  Pass None for any style
    argument to leave the default formatting in place.
    """
    for col_idx, val in enumerate(values, start=1):
        cell = ws.cell(row=row_num, column=col_idx, value=val)
        if font:
            cell.font = font
        if fill:
            cell.fill = fill
        if alignment:
            cell.alignment = alignment
        if number_format:
            cell.number_format = number_format


def _autofit_columns(ws: Worksheet, *, min_width: int = 8, max_width: int = 50) -> None:
    """Approximate column auto-fit based on cell content length.

    openpyxl does not have a built-in auto-fit; this heuristic matches the
    approach used in the existing export.py module.
    min_width / max_width prevent columns from being too narrow or too wide.
    """
    col_widths: Dict[int, int] = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None:
                continue
            content_len = len(str(cell.value))
            current = col_widths.get(cell.column, 0)
            col_widths[cell.column] = max(current, content_len)

    for col_idx, width in col_widths.items():
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = max(min_width, min(width + 2, max_width))


def _apply_header_style(ws: Worksheet, row_num: int = 1) -> None:
    """Apply bold + centre alignment to every cell in the given row (default: row 1)."""
    for cell in ws[row_num]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _currency_fmt(col_letter: str, *, from_row: int = 2, to_row: int) -> Tuple[str, int, int]:
    """Return (column_letter, from_row, to_row) for applying currency format.

    Helper used in number-format loops — returns the tuple so callers can
    apply '#,##0.00' to currency columns without hardcoding row ranges.
    """
    # Not used directly as a function — kept as a docstring helper.
    return col_letter, from_row, to_row


def _apply_number_formats(
    ws: Worksheet,
    *,
    currency_cols: List[int],
    pct_cols: Optional[List[int]] = None,
    max_row: int,
) -> None:
    """Apply Indian currency format to specified columns, percentage format to pct_cols.

    Applies from row 2 to max_row (inclusive), skipping row 1 (header).
    currency_cols: list of 1-based column indices to format as #,##0.00
    pct_cols:      list of 1-based column indices to format as 0.00%
    """
    for col_idx in currency_cols:
        for row_idx in range(2, max_row + 1):
            ws.cell(row=row_idx, column=col_idx).number_format = "#,##0.00"
    if pct_cols:
        for col_idx in pct_cols:
            for row_idx in range(2, max_row + 1):
                ws.cell(row=row_idx, column=col_idx).number_format = "0.00%"


def _add_excel_table(
    ws: Worksheet,
    *,
    display_name: str,
    style_name: str = "TableStyleMedium9",
) -> None:
    """Wrap all data in ws as an Excel Table with stripe rows.

    Safe: skips if the sheet is empty or has only one row.
    display_name must be unique across the workbook.
    """
    if ws.max_row < 2 or ws.max_column < 1:
        return
    table_ref = (
        f"A1:{ws.cell(row=ws.max_row, column=ws.max_column).coordinate}"
    )
    tab = Table(displayName=display_name, ref=table_ref)
    tab.tableStyleInfo = TableStyleInfo(
        name=style_name,
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    ws.add_table(tab)
