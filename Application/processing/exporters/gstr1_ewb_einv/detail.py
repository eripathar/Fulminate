from __future__ import annotations

import warnings
from typing import List, Optional

from openpyxl.worksheet.worksheet import Worksheet

from Application.processing.reco.gstr1_ewb_einv.ewb_threshold import get_threshold
from Application.processing.reco.gstr1_ewb_einv.workflow import RecoOutput

from .style import STATUS_FILLS, _add_excel_table, _apply_header_style, _apply_number_formats, _autofit_columns, _write_row, fmt_date, round2, to_text


# Column order for full_reco sheet (matches reco engine output + Diff G1-EInv added)

_FULL_RECO_COLS: List[str] = [
    "Section",
    "G1 GSTIN", "G1 Name", "G1 Inv No", "G1 Inv Dt",
    "G1 Inv Val", "G1 Taxable", "G1 IGST", "G1 CGST", "G1 SGST", "G1 Cess",
    "G1 Rate", "G1 HSN", "G1 POS", "G1 RC",
    "EWB Inv No", "EWB Inv Dt", "EWB Inv Val", "EWB Taxable",
    "EWB Cess", "EWB Rate", "EWB Appl %",
    "EInv Inv No", "EInv Inv Dt", "EInv Inv Val", "EInv Taxable",
    "EInv IGST", "EInv CGST", "EInv SGST", "EInv Cess",
    "EInv IRN", "EInv IRN Dt", "EInv Status", "EInv Autopop",
    "Diff Taxable",    # G1 Taxable − EWB Taxable  (from reco engine)
    "Diff Cess",       # G1 Cess − EWB Cess         (from reco engine)
    "Diff G1-EInv",    # G1 Taxable − EInv Taxable  (computed here — see TODO above)
    "EWB Threshold", "EWB Threshold Value",
    "EWB Status", "EInv Reco Status", "Match Step",
    "Status", "Notes",
]

# Columns that should receive currency number format (#,##0.00)
_FULL_RECO_CURRENCY_COLS: List[str] = [
    "G1 Inv Val", "G1 Taxable", "G1 IGST", "G1 CGST", "G1 SGST", "G1 Cess",
    "EWB Inv Val", "EWB Taxable", "EWB Cess",
    "EInv Inv Val", "EInv Taxable", "EInv IGST", "EInv CGST", "EInv SGST", "EInv Cess",
    "Diff Taxable", "Diff Cess", "Diff G1-EInv",
    "EWB Threshold Value",
]


def _build_full_reco_sheet(ws: Worksheet, reco: RecoOutput) -> None:
    """Write the full_reco sheet.

    Steps:
      1. Compute Diff G1-EInv per row (G1 Taxable − EInv Taxable)
      2. Write header row
      3. Write data rows
      4. Apply row-level pastel fill based on Status column value
      5. Apply currency number formats
      6. Add Excel Table
      7. Freeze pane at A2
    """
    rows = reco.full_reco_rows
    if not rows:
        ws.append(["(no data)"])
        ws.freeze_panes = "A2"
        return

    # ── Step 1: Enrich rows with Diff G1-EInv ────────────────────────────────
    # This column is not emitted by the reco engine; we add it here so the
    # full_reco sheet has both diff columns side-by-side.
    enriched: List[dict] = []
    for row in rows:
        r = dict(row)   # shallow copy — don't mutate reco.full_reco_rows
        g1_tax   = r.get("G1 Taxable")
        einv_tax = r.get("EInv Taxable")
        if g1_tax is not None and einv_tax is not None:
            try:
                r["Diff G1-EInv"] = round2(float(g1_tax) - float(einv_tax))
            except (TypeError, ValueError):
                r["Diff G1-EInv"] = None
        else:
            r["Diff G1-EInv"] = None
        enriched.append(r)

    # ── Step 2: Write header ──────────────────────────────────────────────────
    # Only include columns that exist in _FULL_RECO_COLS; skip extras gracefully
    available_cols = [c for c in _FULL_RECO_COLS if c in enriched[0] or c == "Diff G1-EInv"]
    # Add any columns from data that are not in _FULL_RECO_COLS (e.g. future fields)
    extra_cols = [k for k in enriched[0].keys()
                  if k not in available_cols and not k.startswith("_")]
    all_cols = available_cols + extra_cols

    ws.append(all_cols)

    # ── Step 3: Write data rows ───────────────────────────────────────────────
    for r in enriched:
        row_vals = [r.get(c) for c in all_cols]
        ws.append(row_vals)

    max_data_row = ws.max_row

    # ── Step 4: Identify Status column index ──────────────────────────────────
    header_map = {
        str(ws.cell(row=1, column=c).value or "").strip(): c
        for c in range(1, ws.max_column + 1)
    }
    status_col_idx = header_map.get("Status")

    # ── Step 5: Row-level pastel fill by Status ───────────────────────────────
    if status_col_idx:
        for r_idx in range(2, max_data_row + 1):
            status_val = str(ws.cell(row=r_idx, column=status_col_idx).value or "").strip()
            fill = STATUS_FILLS.get(status_val)
            if not fill:
                continue
            for c_idx in range(1, ws.max_column + 1):
                ws.cell(row=r_idx, column=c_idx).fill = fill

    # ── Step 6: Currency number format ───────────────────────────────────────
    for col_name in _FULL_RECO_CURRENCY_COLS:
        c_idx = header_map.get(col_name)
        if not c_idx:
            continue
        for r_idx in range(2, max_data_row + 1):
            ws.cell(row=r_idx, column=c_idx).number_format = "#,##0.00"

    # ── Step 7: Apply header style ────────────────────────────────────────────
    _apply_header_style(ws, row_num=1)

    # ── Step 8: Excel Table ───────────────────────────────────────────────────
    try:
        _add_excel_table(ws, display_name="FullReco")
    except Exception as exc:
        warnings.warn(f"full_reco: Excel Table skipped — {exc}")

    # ── Step 9: Freeze panes at A2 ────────────────────────────────────────────
    ws.freeze_panes = "A2"

    # ── Step 10: Column widths ────────────────────────────────────────────────
    _autofit_columns(ws)


# ===========================================================================
# SECTION 6: Raw sheets builder (G1_raw, EWB_raw, EINV_raw)
# ===========================================================================
#
# G1_raw  — GSTR-1 rows as loaded by gstr1_ewb_einv_loaders.load_gstr1()
# EWB_raw — EWB rows as loaded; EWB Threshold column populated for ALL rows
#           (including orphans — per user requirement Q9)
# EINV_raw — E-Invoice rows as loaded by load_einv()
#
# Private/internal columns (starting with "_") are stripped before writing.
# ---------------------------------------------------------------------------

# Columns to exclude from raw sheets (internal reco engine markers)
_EXCLUDE_PREFIXES = ("_",)


def _strip_internal_cols(rows: List[dict]) -> List[dict]:
    """Remove columns starting with '_' from each row dict.

    These are internal normalisation/tracking fields (e.g. _row_id, _inv_norm,
    _irn_valid, _autopop_ok) that are not meaningful in the output sheet.

    Preserves column order: starts with keys from rows[0] then appends any
    new keys encountered in subsequent rows (excluding internal markers).
    """
    if not rows:
        return []

    # Start with keys from the first row (preserve order)
    seen_keys = set()
    keys_to_keep = []

    # Add all non-internal keys from rows[0]
    for k in rows[0].keys():
        if not k.startswith("_"):
            keys_to_keep.append(k)
            seen_keys.add(k)

    # Add any new non-internal keys from subsequent rows
    for row in rows[1:]:
        for k in row.keys():
            if not k.startswith("_") and k not in seen_keys:
                keys_to_keep.append(k)
                seen_keys.add(k)

    return [{k: r.get(k) for k in keys_to_keep} for r in rows]


def _populate_ewb_threshold_column(rows: List[dict]) -> List[dict]:
    """Add 'EWB Threshold' and 'EWB Threshold Value' columns to EWB raw rows.

    For each EWB row, determine the applicable threshold using the
    ewb_threshold.get_threshold() function — same logic the reco engine uses.
    This ensures threshold info is visible even for orphan EWB rows that
    never matched a G1 row (per user requirement Q9).

    The threshold is computed from the EWB row's own supplier GSTIN + POS
    (place_of_supply), which is available in every EWB row.

    get_threshold() signature (from ewb_threshold.py):
        get_threshold(supplier_gstin, pos, invoice_value, hsn="", supply_type_flag="")
        Returns ThresholdResult with fields:
            threshold_label: str
            threshold_applied: int   (0 = exempt)
    """
    enriched: List[dict] = []
    for row in rows:
        r = dict(row)
        # EWB row fields used for threshold: supplier GSTIN + place_of_supply
        # Note: EWB rows use 'gstin' for the supplier GSTIN field (set by ewb_parser)
        supplier_gstin = to_text(r.get("gstin", r.get("recipient_gstin", ""))).strip().upper()
        pos            = to_text(r.get("place_of_supply", "")).strip()
        invoice_val    = r.get("document_value", r.get("taxable_value", 0.0))
        hsn            = to_text(r.get("hsn_code", "")).strip()

        try:
            result = get_threshold(
                supplier_gstin,
                pos,
                float(invoice_val or 0),
                hsn,
            )
            threshold_label = result.threshold_label
            threshold_value = result.threshold_applied
        except Exception:
            # get_threshold may raise if state codes are unrecognised
            # — fall back to interstate default gracefully (empty GSTIN → interstate assumed)
            try:
                result = get_threshold("", "", float(invoice_val or 0), hsn)
                threshold_label = result.threshold_label
                threshold_value = result.threshold_applied
            except Exception:
                threshold_label  = "Unknown"
                threshold_value  = 0

        r["EWB Threshold"]       = threshold_label
        r["EWB Threshold Value"] = threshold_value if threshold_value > 0 else ""
        enriched.append(r)
    return enriched


def _write_raw_sheet(
    ws: Worksheet,
    rows: List[dict],
    *,
    sheet_label: str,
    apply_threshold: bool = False,
    currency_col_names: Optional[List[str]] = None,
) -> None:
    """Write a raw data sheet (G1_raw / EWB_raw / EINV_raw).

    Strips internal _* columns, optionally adds threshold columns (EWB only),
    applies currency format, freezes row 1, and auto-fits columns.
    """
    if not rows:
        ws.append([f"(no {sheet_label} data)"])
        ws.freeze_panes = "A2"
        return

    cleaned = _strip_internal_cols(rows)

    if apply_threshold:
        cleaned = _populate_ewb_threshold_column(cleaned)

    # Write header
    all_keys = list(cleaned[0].keys())
    ws.append(all_keys)

    # Write data
    for r in cleaned:
        ws.append([r.get(k) for k in all_keys])

    max_row = ws.max_row

    # Apply header style
    _apply_header_style(ws, row_num=1)

    # Currency number format
    if currency_col_names:
        header_map = {
            str(ws.cell(row=1, column=c).value or "").strip(): c
            for c in range(1, ws.max_column + 1)
        }
        for col_name in currency_col_names:
            c_idx = header_map.get(col_name)
            if not c_idx:
                continue
            for r_idx in range(2, max_row + 1):
                ws.cell(row=r_idx, column=c_idx).number_format = "#,##0.00"

    # Freeze row 1
    ws.freeze_panes = "A2"

    # Auto-fit columns
    _autofit_columns(ws)


# ===========================================================================
# SECTION 7: HSN_reco sheet builder
# ===========================================================================
#
# HSN aggregate comparison — G1 HSN totals vs EWB HSN totals vs EInv HSN totals.
# The reco engine produces hsn_reco_rows which already have the comparison data.
# This sheet is a straight dump with pastel fill on Status, freeze + autofit.
# ---------------------------------------------------------------------------

# Currency columns expected in HSN reco rows
_HSN_RECO_CURRENCY_COLS = [
    "G1 Taxable", "G1 IGST", "G1 CGST", "G1 SGST", "G1 Cess",
    "EWB Taxable", "EWB Cess",
    "EInv Taxable", "EInv IGST", "EInv CGST", "EInv SGST", "EInv Cess",
    "Diff Taxable", "Diff Cess", "Diff G1-EInv",
]


def _build_hsn_reco_sheet(ws: Worksheet, reco: RecoOutput) -> None:
    """Write the HSN_reco sheet.

    Rows come from reco.hsn_reco_rows (emitted by the HSN section match in
    gstr1_ewb_einv_reco._match_hsn_section).  Each row has the same column
    structure as full_reco rows but with HSN-aggregate semantics.

    Row-level fill is applied based on the "Status" column.
    """
    rows = reco.hsn_reco_rows
    if not rows:
        ws.append(["(no HSN reco data)"])
        ws.freeze_panes = "A2"
        return

    # Strip internal columns
    cleaned = _strip_internal_cols(rows)

    # Write header
    all_keys = list(cleaned[0].keys())
    ws.append(all_keys)

    # Write data
    for r in cleaned:
        ws.append([r.get(k) for k in all_keys])

    max_row = ws.max_row

    # Header style
    _apply_header_style(ws, row_num=1)

    # Build header map for column lookups
    header_map = {
        str(ws.cell(row=1, column=c).value or "").strip(): c
        for c in range(1, ws.max_column + 1)
    }

    # Row-level fill by Status
    status_col_idx = header_map.get("Status")
    if status_col_idx:
        for r_idx in range(2, max_row + 1):
            status_val = str(ws.cell(row=r_idx, column=status_col_idx).value or "").strip()
            fill = STATUS_FILLS.get(status_val)
            if not fill:
                continue
            for c_idx in range(1, ws.max_column + 1):
                ws.cell(row=r_idx, column=c_idx).fill = fill

    # Currency format
    for col_name in _HSN_RECO_CURRENCY_COLS:
        c_idx = header_map.get(col_name)
        if not c_idx:
            continue
        for r_idx in range(2, max_row + 1):
            ws.cell(row=r_idx, column=c_idx).number_format = "#,##0.00"

    # Excel Table
    try:
        _add_excel_table(ws, display_name="HSNReco")
    except Exception as exc:
        warnings.warn(f"HSN_reco: Excel Table skipped — {exc}")

    ws.freeze_panes = "A2"
    _autofit_columns(ws)

