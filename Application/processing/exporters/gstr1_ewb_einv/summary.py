from __future__ import annotations

from datetime import date as date, datetime
from typing import Any, Dict, List

import pandas as pd
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.worksheet import Worksheet

from Application.processing.reco.gstr1_ewb_einv.workflow import RecoOutput

from .style import (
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
    STATUS_FILLS,
    STATUS_FUZZY,
    STATUS_IN_EINV_ONLY,
    STATUS_IN_EWB_ONLY,
    STATUS_IN_G1_ONLY,
    STATUS_MATCH,
    STATUS_MINOR_MISMATCH,
    STATUS_MISMATCH,
    STATUS_ORDER as STATUS_ORDER,
    _HEADER_FILL,
    _HEADER_FONT,
    _SUBHDR_FILL,
    _SUBHDR_FONT,
    _TOTAL_FONT,
    _write_row,
    _autofit_columns as _autofit_columns,
    _apply_header_style as _apply_header_style,
    _currency_fmt as _currency_fmt,
    _apply_number_formats as _apply_number_formats,
    _add_excel_table as _add_excel_table,
    fmt_date as fmt_date,
    round2,
    to_text as to_text,
)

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
# SECTION 4: Summary sheet builder
# ===========================================================================
#
# The Summary sheet contains four stacked tables, separated by blank rows:
#
#   Table 1: G1 section-wise breakdown
#   Table 2: EWB status buckets
#   Table 3: E-Invoice section-wise (with expanded sub-rows per section)
#   Table 4: Match analysis (overall Status column)
#
# All numeric values are written as Python floats so Excel can sum/filter.
# Status header cells receive the same pastel fill used on full_reco rows.
# ---------------------------------------------------------------------------

# Blank rows between stacked tables
_SUMMARY_GAP = 2


def _df_full_reco(reco: RecoOutput) -> pd.DataFrame:
    """Convert full_reco_rows list to a DataFrame — computed once, reused by all tables."""
    if not reco.full_reco_rows:
        return pd.DataFrame()
    return pd.DataFrame(reco.full_reco_rows)


def _safe_col(df: pd.DataFrame, col: str, default: Any = 0.0) -> pd.Series:
    """Return df[col] if the column exists, else a Series of defaults."""
    if col in df.columns:
        return df[col]
    return pd.Series([default] * len(df), index=df.index)


def _sum_col(df: pd.DataFrame, col: str) -> float:
    """Sum a column safely, returning 0.0 for missing / non-numeric columns."""
    if col not in df.columns:
        return 0.0
    try:
        return float(pd.to_numeric(df[col], errors="coerce").fillna(0.0).sum())
    except Exception:
        return 0.0


def _build_summary_sheet(ws: Worksheet, reco: RecoOutput, *, start_row: int = 1) -> None:
    """Write all four stacked summary tables to ws.

    Layout:
      Row 1         : title row — "GSTR-1 × EWB × E-Invoice Reconciliation Summary"
      Row 2         : blank
      Rows 3+       : Table 1 — G1 section-wise
      gap rows
      Rows +        : Table 2 — EWB status buckets
      gap rows
      Rows +        : Table 3 — EInv section breakdown
      gap rows
      Rows +        : Table 4 — Match analysis
    """
    df = _df_full_reco(reco)

    current_row = start_row

    # ── Workbook title ───────────────────────────────────────────────────────
    title_cell = ws.cell(row=current_row, column=1,
                          value="GSTR-1 × EWB × E-Invoice Reconciliation — Summary")
    title_cell.font = Font(bold=True, size=13)
    title_cell.alignment = Alignment(horizontal="left")
    # Metadata cells in column 3+
    ws.cell(row=current_row, column=4, value="Generated:").font = _SUBHDR_FONT
    ws.cell(row=current_row, column=5,
             value=datetime.now().strftime("%d-%m-%Y %H:%M"))

    current_row += 1

    # Data counts row
    ws.cell(row=current_row, column=1, value="Source Counts →").font = _SUBHDR_FONT
    ws.cell(row=current_row, column=2, value=f"GSTR-1 rows: {reco.g1_count}")
    ws.cell(row=current_row, column=3, value=f"EWB rows: {reco.ewb_count}")
    ws.cell(row=current_row, column=4, value=f"E-Invoice rows: {reco.einv_count}")
    current_row += 2   # blank row before first table

    # ── Table 1: G1 Section-wise ─────────────────────────────────────────────
    current_row = _write_g1_section_table(ws, df, current_row)
    current_row += _SUMMARY_GAP

    # ── Table 2: EWB Status Buckets ──────────────────────────────────────────
    current_row = _write_ewb_bucket_table(ws, df, reco, current_row)
    current_row += _SUMMARY_GAP

    # ── Table 3: E-Invoice Section Breakdown ─────────────────────────────────
    current_row = _write_einv_section_table(ws, df, current_row)
    current_row += _SUMMARY_GAP

    # ── Table 4: Match Analysis ───────────────────────────────────────────────
    current_row = _write_match_table(ws, df, reco, current_row)

    # Style summary sheet
    ws.freeze_panes = "A3"   # freeze title + counts rows
    ws.column_dimensions["A"].width = 48
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 14
    ws.column_dimensions["D"].width = 14
    ws.column_dimensions["E"].width = 14
    ws.column_dimensions["F"].width = 14
    ws.column_dimensions["G"].width = 14
    ws.column_dimensions["H"].width = 14


def _write_table_title(
    ws: Worksheet,
    row_num: int,
    title: str,
    n_cols: int = 8,
) -> None:
    """Write a dark-navy title row spanning n_cols columns."""
    cell = ws.cell(row=row_num, column=1, value=title)
    cell.font = _HEADER_FONT
    cell.fill = _HEADER_FILL
    cell.alignment = Alignment(horizontal="left", vertical="center")
    # Shade remaining columns in same row for visual continuity
    for c in range(2, n_cols + 1):
        ws.cell(row=row_num, column=c).fill = _HEADER_FILL


def _write_subheader(ws: Worksheet, row_num: int, cols: List[str]) -> None:
    """Write a light-blue sub-header row for a summary table."""
    for idx, label in enumerate(cols, start=1):
        cell = ws.cell(row=row_num, column=idx, value=label)
        cell.font = _SUBHDR_FONT
        cell.fill = _SUBHDR_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _write_g1_section_table(
    ws: Worksheet,
    df: pd.DataFrame,
    start_row: int,
) -> int:
    """Write Table 1: G1 section-wise breakdown.

    Columns: Section | Inv Count | Inv Value | Taxable | IGST | CGST | SGST | Cess
    One row per section found in data, ordered by _G1_SECTION_ORDER.
    A TOTAL row is appended at the bottom.

    Returns the next available row number after this table.
    """
    cols = ["Section", "Inv Count", "Inv Value", "Taxable", "IGST", "CGST", "SGST", "Cess"]
    n_cols = len(cols)

    _write_table_title(ws, start_row, "Table 1 — GSTR-1 Section-Wise Breakdown", n_cols)
    start_row += 1
    _write_subheader(ws, start_row, cols)
    start_row += 1

    total_count = 0
    total_val   = 0.0
    total_tax   = 0.0
    total_igst  = 0.0
    total_cgst  = 0.0
    total_sgst  = 0.0
    total_cess  = 0.0

    if df.empty:
        # No data — write a single placeholder row
        ws.cell(row=start_row, column=1, value="(no data)")
        return start_row + 1

    # Build section list: ordered by _G1_SECTION_ORDER, then any extras at end
    sections_in_data: List[str] = []
    for sec in _G1_SECTION_ORDER:
        if sec in df.get("Section", pd.Series(dtype=str)).values:
            sections_in_data.append(sec)
    # Append any sections not in the predefined order
    for sec in df["Section"].dropna().unique():
        if sec not in sections_in_data:
            sections_in_data.append(str(sec))

    for sec in sections_in_data:
        mask = df["Section"].astype(str).str.upper() == sec.upper()
        sub = df[mask]
        if sub.empty:
            continue
        count = len(sub)
        inv_val = round2(_sum_col(sub, "G1 Inv Val"))
        taxable = round2(_sum_col(sub, "G1 Taxable"))
        igst    = round2(_sum_col(sub, "G1 IGST"))
        cgst    = round2(_sum_col(sub, "G1 CGST"))
        sgst    = round2(_sum_col(sub, "G1 SGST"))
        cess    = round2(_sum_col(sub, "G1 Cess"))

        total_count += count
        total_val   += inv_val
        total_tax   += taxable
        total_igst  += igst
        total_cgst  += cgst
        total_sgst  += sgst
        total_cess  += cess

        row_vals = [sec, count, inv_val, taxable, igst, cgst, sgst, cess]
        _write_row(ws, start_row, row_vals)
        # Apply number format to numeric cols
        for c_off, val in enumerate(row_vals[2:], start=3):
            ws.cell(row=start_row, column=c_off).number_format = "#,##0.00"
        start_row += 1

    # Total row
    total_vals = ["TOTAL", total_count, round2(total_val), round2(total_tax),
                  round2(total_igst), round2(total_cgst), round2(total_sgst), round2(total_cess)]
    _write_row(ws, start_row, total_vals, font=_TOTAL_FONT)
    for c_off in range(3, n_cols + 1):
        ws.cell(row=start_row, column=c_off).number_format = "#,##0.00"
    start_row += 1

    return start_row


def _write_ewb_bucket_table(
    ws: Worksheet,
    df: pd.DataFrame,
    reco: RecoOutput,
    start_row: int,
) -> int:
    """Write Table 2: EWB status buckets.

    Columns: EWB Status | Description | Count | Taxable Value
    Uses the "EWB Status" column from full_reco rows.
    EWB orphan rows (in_ewb_only) use EWB Taxable column.

    Returns the next available row number.
    """
    cols = ["EWB Status Code", "Description", "Count", "Taxable Value"]
    n_cols = len(cols)

    _write_table_title(ws, start_row, "Table 2 — EWB Status Buckets", n_cols)
    start_row += 1
    _write_subheader(ws, start_row, cols)
    start_row += 1

    if df.empty:
        ws.cell(row=start_row, column=1, value="(no data)")
        return start_row + 1

    # Build EWB status counts from the "EWB Status" column
    ewb_status_col = "EWB Status"
    g1_taxable_col = "G1 Taxable"
    ewb_taxable_col = "EWB Taxable"

    grand_count   = 0
    grand_taxable = 0.0

    for bucket_status in _EWB_BUCKET_ORDER:
        if bucket_status == STATUS_IN_EWB_ONLY:
            # Orphan EWB rows: Status column (not EWB Status column)
            mask = df["Status"].astype(str).str.strip() == STATUS_IN_EWB_ONLY
            taxable_col = ewb_taxable_col
        else:
            if ewb_status_col not in df.columns:
                continue
            mask = df[ewb_status_col].astype(str).str.strip() == bucket_status
            # Use G1 Taxable for G1-anchored rows; EWB Taxable for orphans
            taxable_col = g1_taxable_col

        sub = df[mask]
        count   = len(sub)
        taxable = round2(_sum_col(sub, taxable_col))

        if count == 0:
            continue   # Omit empty buckets — keeps summary clean

        label = _EWB_BUCKET_LABELS.get(bucket_status, STATUS_DISPLAY.get(bucket_status, bucket_status))
        row_vals = [bucket_status, label, count, taxable]
        _write_row(ws, start_row, row_vals)
        # Status code cell gets the pastel fill of that status
        fill = STATUS_FILLS.get(bucket_status)
        if fill:
            ws.cell(row=start_row, column=1).fill = fill
        ws.cell(row=start_row, column=4).number_format = "#,##0.00"

        grand_count   += count
        grand_taxable += taxable
        start_row += 1

    # Total row
    _write_row(ws, start_row, ["", "TOTAL", grand_count, round2(grand_taxable)],
               font=_TOTAL_FONT)
    ws.cell(row=start_row, column=4).number_format = "#,##0.00"
    start_row += 1

    return start_row


def _write_einv_section_table(
    ws: Worksheet,
    df: pd.DataFrame,
    start_row: int,
) -> int:
    """Write Table 3: E-Invoice section breakdown with expanded sub-rows.

    For each applicable section (B2B, B2BA, CDNR, CDNRA):
      - Valid IRN
      - Cancelled IRN
      - Auto-Populated to GSTR-1
      - Autopop Pending
      - Autopop Failed / Not Initiated

    Columns: Section | Sub-Status | Count | Taxable | IGST | CGST | SGST | Cess

    EInv amounts come from the EInv side columns in full_reco
    (EInv Taxable, EInv IGST, EInv CGST, EInv SGST, EInv Cess).

    Returns the next available row number.
    """
    cols = ["Section", "E-Invoice Sub-Status", "Count",
            "EInv Taxable", "EInv IGST", "EInv CGST", "EInv SGST", "EInv Cess"]
    n_cols = len(cols)

    _write_table_title(ws, start_row, "Table 3 — E-Invoice Section Breakdown", n_cols)
    start_row += 1
    _write_subheader(ws, start_row, cols)
    start_row += 1

    if df.empty:
        ws.cell(row=start_row, column=1, value="(no data)")
        return start_row + 1

    # Columns used for EInv amounts
    e_taxable_col = "EInv Taxable"
    e_igst_col    = "EInv IGST"
    e_cgst_col    = "EInv CGST"
    e_sgst_col    = "EInv SGST"
    e_cess_col    = "EInv Cess"

    # EInv rows in full_reco: those that have an IRN (EInv IRN non-empty)
    irn_col      = "EInv IRN"
    status_col   = "EInv Status"      # "1" = Valid, "0" = Cancelled (portal code)
    autopop_col  = "EInv Autopop"

    for sec in _EINV_SECTION_ORDER:
        mask_sec = df["Section"].astype(str).str.upper() == sec.upper()
        sub_sec = df[mask_sec]
        if sub_sec.empty:
            continue

        # Filter to rows that have an IRN (i.e., EInv was present)
        if irn_col in sub_sec.columns:
            mask_irn = sub_sec[irn_col].astype(str).str.strip().ne("")
        else:
            mask_irn = pd.Series([False] * len(sub_sec), index=sub_sec.index)
        sub_einv = sub_sec[mask_irn]

        if sub_einv.empty:
            continue

        # Section header row (light shading, no fill — just bold label)
        ws.cell(row=start_row, column=1, value=sec).font = _SUBHDR_FONT
        ws.cell(row=start_row, column=1).fill = _SUBHDR_FILL
        ws.cell(row=start_row, column=2, value="— Section Total —").font = _SUBHDR_FONT
        ws.cell(row=start_row, column=2).fill = _SUBHDR_FILL
        for c in range(3, n_cols + 1):
            ws.cell(row=start_row, column=c).fill = _SUBHDR_FILL
        # Write section-level totals in the header row
        ws.cell(row=start_row, column=3, value=len(sub_einv)).font = _SUBHDR_FONT
        for c_off, col_name in enumerate([e_taxable_col, e_igst_col, e_cgst_col,
                                           e_sgst_col, e_cess_col], start=4):
            val = round2(_sum_col(sub_einv, col_name))
            cell = ws.cell(row=start_row, column=c_off, value=val)
            cell.font = _SUBHDR_FONT
            cell.number_format = "#,##0.00"
        start_row += 1

        # ── Sub-row 1: Valid IRN ──────────────────────────────────────────────
        if status_col in sub_einv.columns:
            mask_valid = sub_einv[status_col].astype(str).str.strip().isin(["1", "Valid", "valid"])
        else:
            mask_valid = pd.Series([False] * len(sub_einv), index=sub_einv.index)
        sub_valid = sub_einv[mask_valid]
        _write_einv_sub_row(ws, start_row, sec, "Valid IRN", sub_valid,
                             e_taxable_col, e_igst_col, e_cgst_col, e_sgst_col, e_cess_col)
        start_row += 1

        # ── Sub-row 2: Cancelled IRN ─────────────────────────────────────────
        if status_col in sub_einv.columns:
            mask_cancelled = sub_einv[status_col].astype(str).str.strip().isin(
                ["0", "Cancelled", "cancelled"])
        else:
            mask_cancelled = pd.Series([False] * len(sub_einv), index=sub_einv.index)
        sub_cancelled = sub_einv[mask_cancelled]
        _write_einv_sub_row(ws, start_row, sec, "Cancelled IRN", sub_cancelled,
                             e_taxable_col, e_igst_col, e_cgst_col, e_sgst_col, e_cess_col)
        start_row += 1

        # ── Sub-row 3/4/5: Autopop breakdown (from valid IRNs only) ──────────
        if autopop_col in sub_valid.columns:
            autopop_raw = sub_valid[autopop_col].astype(str).str.strip().str.lower()

            # Autopop success
            mask_ap_ok = autopop_raw.isin(["auto-populated", "autopopulated", "auto populated"])
            _write_einv_sub_row(ws, start_row, "", "Auto-Populated to GSTR-1",
                                 sub_valid[mask_ap_ok],
                                 e_taxable_col, e_igst_col, e_cgst_col, e_sgst_col, e_cess_col)
            start_row += 1

            # Autopop pending (non-empty but not yet autopopulated)
            mask_ap_pending = (
                autopop_raw.ne("") &
                ~mask_ap_ok &
                ~autopop_raw.isin(["failed", "error", "not initiated", "not auto-populated",
                                    "not auto populated", "not autopopulated"])
            )
            _write_einv_sub_row(ws, start_row, "", "Autopop Pending",
                                 sub_valid[mask_ap_pending],
                                 e_taxable_col, e_igst_col, e_cgst_col, e_sgst_col, e_cess_col)
            start_row += 1

            # Autopop failed / not initiated
            mask_ap_fail = ~mask_ap_ok & ~mask_ap_pending
            _write_einv_sub_row(ws, start_row, "", "Autopop Failed / Not Initiated",
                                 sub_valid[mask_ap_fail],
                                 e_taxable_col, e_igst_col, e_cgst_col, e_sgst_col, e_cess_col)
            start_row += 1
        else:
            # autopop_col missing — write a single N/A sub-row
            ws.cell(row=start_row, column=2, value="Autopop status not available")
            start_row += 1

    return start_row


def _write_einv_sub_row(
    ws: Worksheet,
    row_num: int,
    section: str,
    sub_label: str,
    sub_df: pd.DataFrame,
    taxable_col: str,
    igst_col: str,
    cgst_col: str,
    sgst_col: str,
    cess_col: str,
) -> None:
    """Write a single EInv sub-row to the summary sheet.

    Indents the sub-label with two spaces for readability.
    Writes 0 count / 0.00 values even when sub_df is empty (keep all rows visible).
    """
    count   = len(sub_df)
    taxable = round2(_sum_col(sub_df, taxable_col))
    igst    = round2(_sum_col(sub_df, igst_col))
    cgst    = round2(_sum_col(sub_df, cgst_col))
    sgst    = round2(_sum_col(sub_df, sgst_col))
    cess    = round2(_sum_col(sub_df, cess_col))

    vals = [section, f"  {sub_label}", count, taxable, igst, cgst, sgst, cess]
    _write_row(ws, row_num, vals)
    for c_off in range(4, 9):
        ws.cell(row=row_num, column=c_off).number_format = "#,##0.00"


def _write_match_table(
    ws: Worksheet,
    df: pd.DataFrame,
    reco: RecoOutput,
    start_row: int,
) -> int:
    """Write Table 4: Match analysis — high-level G1 vs EWB and G1 vs EInv diff columns.

    Columns: Status Code | Description | Count | G1 Taxable | EWB Taxable |
             Diff (G1-EWB) Taxable | EInv Taxable | Diff (G1-EInv) Taxable

    Two diff columns are shown side-by-side so the reader can compare the
    G1↔EWB delta versus the G1↔EInv delta at a glance.

    Returns the next available row number.
    """
    cols = ["Status", "Description", "Count",
            "G1 Taxable", "EWB Taxable", "Diff G1-EWB",
            "EInv Taxable", "Diff G1-EInv"]
    n_cols = len(cols)

    _write_table_title(ws, start_row, "Table 4 — Match Analysis", n_cols)
    start_row += 1
    _write_subheader(ws, start_row, cols)
    start_row += 1

    if df.empty:
        ws.cell(row=start_row, column=1, value="(no data)")
        return start_row + 1

    grand_count    = 0
    grand_g1_tax   = 0.0
    grand_ewb_tax  = 0.0
    grand_einv_tax = 0.0

    for bucket_status in _MATCH_BUCKET_ORDER:
        mask = df["Status"].astype(str).str.strip() == bucket_status
        sub  = df[mask]
        count = len(sub)
        if count == 0:
            continue

        g1_tax   = round2(_sum_col(sub, "G1 Taxable"))
        ewb_tax  = round2(_sum_col(sub, "EWB Taxable"))
        einv_tax = round2(_sum_col(sub, "EInv Taxable"))

        # Diff G1-EWB: G1 Taxable − EWB Taxable (use existing Diff Taxable col if available)
        if "Diff Taxable" in sub.columns:
            diff_ewb = round2(_sum_col(sub, "Diff Taxable"))
        else:
            diff_ewb = round2(g1_tax - ewb_tax)

        # Diff G1-EInv: G1 Taxable − EInv Taxable
        # NOTE: This is the second diff column.
        # The reco engine does not emit this column; we compute it here
        # from the G1 Taxable and EInv Taxable values in each row.
        # TODO (wiring): Once reco engine emits "Diff G1-EInv" column,
        #   use that column directly here instead of re-computing.
        diff_einv = round2(g1_tax - einv_tax)

        label = _MATCH_BUCKET_LABELS.get(bucket_status, STATUS_DISPLAY.get(bucket_status, bucket_status))
        row_vals = [bucket_status, label, count,
                    g1_tax, ewb_tax, diff_ewb, einv_tax, diff_einv]
        _write_row(ws, start_row, row_vals)

        # Status code cell: pastel fill to match full_reco colours
        fill = STATUS_FILLS.get(bucket_status)
        if fill:
            ws.cell(row=start_row, column=1).fill = fill

        # Number format for amount columns
        for c_off in range(4, n_cols + 1):
            ws.cell(row=start_row, column=c_off).number_format = "#,##0.00"

        grand_count    += count
        grand_g1_tax   += g1_tax
        grand_ewb_tax  += ewb_tax
        grand_einv_tax += einv_tax
        start_row += 1

    # Grand total row
    grand_diff_ewb  = round2(grand_g1_tax - grand_ewb_tax)
    grand_diff_einv = round2(grand_g1_tax - grand_einv_tax)
    total_vals = ["", "TOTAL", grand_count,
                  round2(grand_g1_tax), round2(grand_ewb_tax), grand_diff_ewb,
                  round2(grand_einv_tax), grand_diff_einv]
    _write_row(ws, start_row, total_vals, font=_TOTAL_FONT)
    for c_off in range(4, n_cols + 1):
        ws.cell(row=start_row, column=c_off).number_format = "#,##0.00"
    start_row += 1

    return start_row

