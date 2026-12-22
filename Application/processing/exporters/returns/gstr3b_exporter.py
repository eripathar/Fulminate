"""
gstr3b_exporter.py
-------------------
Exports GSTR-3B records (one or many months) to a formatted three-sheet Excel workbook.

Module layout 
    gstr3b_exporter_styles.py — palette, style helpers, value extractors
    gstr3b_exporter_form.py   — Sheet 1 builder (_build_form_summary_sheet)
    gstr3b_exporter.py        — Sheet 2 & 3 builders + public API  (this file)

Public API:
    export_gstr3b_to_excel(records, output_path, *, gstin, legal_name, trade_name, fy_label) -> Path
"""

from __future__ import annotations
from Application.excel_metadata import company_name, save_export

from pathlib import Path
from typing import List

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from Application.processing.exporters.returns.gstr3b_exporter_styles import (
    C_HEADER_BG, C_SUBHEAD_BG, C_COL_HEAD_BG, C_ROW_ALT, C_WHITE, C_DARK_TEXT,
    NUM_FMT_Z,
    _Sheet, _section_row, _col_headers, _data_row, _blank_row,
    _build_columns, _by_code, _vals, _vals_many,
)
from Application.processing.exporters.returns.gstr3b_exporter_form import _build_form_summary_sheet
from Application.processing.exporters.returns.gstr3b_sysgen_validation import build_sysgen_validation_sheet
from Application.processing.parsers.gstr3bjson_full import GSTR3BRecord


# ---------------------------------------------------------------------------
# Sheet 2 — ITC & Payment Detail
# ---------------------------------------------------------------------------

def _build_itc_payment_sheet(ws, records: List[GSTR3BRecord],
                              legal_name: str, gstin: str, fy_label: str) -> None:
    sh   = _Sheet(ws)
    cols = _build_columns(records)
    rbc  = _by_code(records)
    n    = len(cols)
    TC   = n + 2

    ws.column_dimensions["A"].width = 54
    for i in range(2, n + 3):
        ws.column_dimensions[get_column_letter(i)].width = 15

    sh.merge(1, 1, 1, TC,
             f"{legal_name.upper()}  |  GSTIN: {gstin}  |  FY {fy_label}",
             bold=True, font_size=12, fg=C_HEADER_BG, font_color=C_DARK_TEXT, align="center")
    ws.row_dimensions[1].height = 22
    sh.merge(2, 1, 2, TC, "GSTR-3B  —  ITC & Payment Detail",
             bold=True, font_size=11, fg=C_SUBHEAD_BG, font_color=C_DARK_TEXT, align="center")
    ws.row_dimensions[2].height = 18
    sh.merge(3, 1, 3, TC, None, fg=C_WHITE, border=False)
    ws.row_dimensions[3].height = 6

    # Row 4: column headers; data starts row 5 → freeze at B5
    _col_headers(sh, 4, cols)
    r = 5

    # ITC Available
    _section_row(sh, r, n, "4(A)  ITC Available — Category-wise", 1); r += 1
    for lbl, pfx in [
        ("(1) Import of Goods",               "t4a1"),
        ("(2) Import of Services",             "t4a2"),
        ("(3) Inward RCM (other than 1 & 2)", "t4a3"),
        ("(4) From ISD",                       "t4a4"),
        ("(5) All Other ITC",                  "t4a5"),
    ]:
        _section_row(sh, r, n, "  " + lbl, 3); r += 1
        for head in ["igst", "cgst", "sgst", "cess"]:
            _data_row(sh, r, f"    {head.upper()}", _vals(rbc, cols, f"{pfx}_{head}")); r += 1
    _data_row(sh, r, "Total ITC Available [A]",
              _vals_many(rbc, cols, "t4a_tot_igst", "t4a_tot_cgst", "t4a_tot_sgst", "t4a_tot_cess"),
              is_total=True); r += 1
    _blank_row(sh, r, n); r += 1

    # ITC Reversed
    _section_row(sh, r, n, "4(B)  ITC Reversed", 1); r += 1
    for lbl, pfx in [("(1) Rules 38/42/43 & Sec 17(5)", "t4b1"), ("(2) Others", "t4b2")]:
        _section_row(sh, r, n, "  " + lbl, 3); r += 1
        for head in ["igst", "cgst", "sgst", "cess"]:
            _data_row(sh, r, f"    {head.upper()}", _vals(rbc, cols, f"{pfx}_{head}")); r += 1
    _data_row(sh, r, "Total ITC Reversed [B]",
              _vals_many(rbc, cols, "t4b_tot_igst", "t4b_tot_cgst", "t4b_tot_sgst", "t4b_tot_cess"),
              is_total=True); r += 1
    _blank_row(sh, r, n); r += 1

    # Net ITC
    _section_row(sh, r, n, "4(C)  Net ITC Available (A − B)", 1); r += 1
    for head, attr in [("IGST", "t4c_igst"), ("CGST", "t4c_cgst"),
                        ("SGST", "t4c_sgst"), ("Cess", "t4c_cess")]:
        _data_row(sh, r, f"  {head}", _vals(rbc, cols, attr), is_total=(head == "Cess")); r += 1
    _blank_row(sh, r, n); r += 1

    # Payment 6.1A
    _section_row(sh, r, n, "6.1(A)  Tax Payment — Other Than RCM", 1); r += 1
    _section_row(sh, r, n, "  Tax Payable", 2); r += 1
    for h, a in [("IGST", "t61a_igst_payable"), ("CGST", "t61a_cgst_payable"),
                  ("SGST", "t61a_sgst_payable"), ("Cess", "t61a_cess_payable")]:
        _data_row(sh, r, f"    {h}", _vals(rbc, cols, a)); r += 1
    _section_row(sh, r, n, "  ITC Cross-Utilisation", 2); r += 1
    for lbl, attr in [
        ("IGST paid by IGST credit",  "t61a_igst_by_igst"),
        ("IGST paid by CGST credit",  "t61a_igst_by_cgst"),
        ("IGST paid by SGST credit",  "t61a_igst_by_sgst"),
        ("CGST paid by IGST credit",  "t61a_cgst_by_igst"),
        ("CGST paid by CGST credit",  "t61a_cgst_by_cgst"),
        ("SGST paid by IGST credit",  "t61a_sgst_by_igst"),
        ("SGST paid by SGST credit",  "t61a_sgst_by_sgst"),
        ("Cess  paid by Cess credit", "t61a_cess_by_cess"),
    ]:
        _data_row(sh, r, f"    {lbl}", _vals(rbc, cols, attr)); r += 1
    _section_row(sh, r, n, "  Cash Paid", 2); r += 1
    for h, a in [("IGST", "t61a_igst_cash"), ("CGST", "t61a_cgst_cash"),
                  ("SGST", "t61a_sgst_cash"), ("Cess", "t61a_cess_cash")]:
        _data_row(sh, r, f"    {h}", _vals(rbc, cols, a)); r += 1
    _section_row(sh, r, n, "  Interest Paid in Cash", 2); r += 1
    for h, a in [("IGST", "t61a_igst_intr"), ("CGST", "t61a_cgst_intr"), ("SGST", "t61a_sgst_intr")]:
        _data_row(sh, r, f"    {h}", _vals(rbc, cols, a)); r += 1
    _section_row(sh, r, n, "  Late Fee Paid in Cash", 2); r += 1
    for h, a in [("CGST", "t61a_cgst_ltfee"), ("SGST", "t61a_sgst_ltfee")]:
        _data_row(sh, r, f"    {h}", _vals(rbc, cols, a)); r += 1
    _blank_row(sh, r, n); r += 1

    # Payment 6.1B
    _section_row(sh, r, n, "6.1(B)  Tax Payment — RCM & u/s 9(5)", 1); r += 1
    _section_row(sh, r, n, "  Tax Payable", 2); r += 1
    for h, a in [("IGST", "t61b_igst_payable"), ("CGST", "t61b_cgst_payable"),
                  ("SGST", "t61b_sgst_payable"), ("Cess", "t61b_cess_payable")]:
        _data_row(sh, r, f"    {h}", _vals(rbc, cols, a)); r += 1
    _section_row(sh, r, n, "  Cash Paid", 2); r += 1
    for h, a in [("IGST", "t61b_igst_cash"), ("CGST", "t61b_cgst_cash"),
                  ("SGST", "t61b_sgst_cash"), ("Cess", "t61b_cess_cash")]:
        _data_row(sh, r, f"    {h}", _vals(rbc, cols, a)); r += 1

    ws.freeze_panes = "B5"


# ---------------------------------------------------------------------------
# Sheet 3 — Raw Data (backward-compatible flat table)
# ---------------------------------------------------------------------------

def _build_raw_data_sheet(ws, records: List[GSTR3BRecord],
                           raw_rows: List[dict],
                           gstin: str, fy_label: str) -> None:
    from Application.processing.exporters.returns.shared import GSTR3B_SUMMARY_COLS

    sh = _Sheet(ws)
    TC = len(GSTR3B_SUMMARY_COLS) + 1

    sh.merge(1, 1, 1, TC,
             f"GSTIN: {gstin}  |  FY: {fy_label}  |  GSTR-3B Raw Data",
             bold=True, fg=C_SUBHEAD_BG, font_color=C_DARK_TEXT, align="center")
    ws.row_dimensions[1].height = 18

    for col_i, hdr in enumerate(GSTR3B_SUMMARY_COLS, start=1):
        sh.cell(2, col_i, hdr, bold=True, fg=C_COL_HEAD_BG,
                font_color=C_DARK_TEXT, align="center")

    for row_i, row in enumerate(raw_rows, start=3):
        bg = C_ROW_ALT if row_i % 2 == 0 else C_WHITE
        for col_i, hdr in enumerate(GSTR3B_SUMMARY_COLS, start=1):
            val = row.get(hdr)
            num_fmt = NUM_FMT_Z if col_i > 1 else None
            align   = "right" if col_i > 1 else "left"
            sh.cell(row_i, col_i, val, fg=bg, align=align, num_fmt=num_fmt)

    ws.column_dimensions["A"].width = 10
    for col_i in range(2, len(GSTR3B_SUMMARY_COLS) + 1):
        ws.column_dimensions[get_column_letter(col_i)].width = 18

    ws.freeze_panes = "A3"


# ---------------------------------------------------------------------------
# SysGen PDF loading
# ---------------------------------------------------------------------------

def _load_sysgen_all_sections(
    records: List[GSTR3BRecord],
    base_dir: Path,
    gstin_folder: str,
) -> dict:
    """Load verified SysGen facts for the validation worksheet."""
    from Application.processing.conso.sysgen_preflight import preflight_sysgen
    from Application.processing.parsers.gstr3bpdf_sections import sections_from_facts

    if not base_dir or not gstin_folder:
        return {}
    prepared = preflight_sysgen(base_dir, gstin_folder, [record.period_code for record in records])
    return {period: sections_from_facts(record.sysgen) if record.sysgen is not None else None
            for period, record in prepared.items()}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def export_gstr3b_to_excel(
    records: List[GSTR3BRecord],
    output_path: Path,
    *,
    gstin: str = "",
    legal_name: str = "",
    trade_name: str = "",
    fy_label: str = "",
    raw_rows: List[dict] = None,
    base_dir: Path = None,
    gstin_folder: str = "",
) -> Path:
    """
    Export GSTR-3B records to a formatted 4-sheet Excel workbook.

    Args:
        records:      Parsed GSTR3BRecord list (any number of months).
        output_path:  Full absolute path for the .xlsx — computed by caller via
                      _next_export_path(), not internally.
        gstin:        GSTIN string.
        legal_name:   Legal name for title block.
        trade_name:   Trade name for Sheet 1 subtitle.
        fy_label:     Financial year label, e.g. "2024-25".
        raw_rows:     Flat dicts from flatten_gstr3b_for_export() for Sheet 3.
        base_dir:     Root downloads directory — used to locate SysGen PDFs.
        gstin_folder: GSTIN_TradeName folder name — used to locate SysGen PDFs.

    Returns:
        Path to the created file.
    """
    if not records:
        raise ValueError("No GSTR-3B records provided.")

    gstin      = gstin      or records[0].gstin
    legal_name = legal_name or gstin
    trade_name = trade_name or ""
    raw_rows   = raw_rows   or []

    wb  = Workbook()
    ws1 = wb.active
    ws1.title = "3B Form Summary"
    _build_form_summary_sheet(ws1, records, legal_name, gstin, trade_name, fy_label)

    ws2 = wb.create_sheet("ITC & Payment Detail")
    _build_itc_payment_sheet(ws2, records, legal_name, gstin, fy_label)

    ws3 = wb.create_sheet("Raw Data")
    _build_raw_data_sheet(ws3, records, raw_rows, gstin, fy_label)

    ws4 = wb.create_sheet("3B SysGen Validation")
    sysgen_data = _load_sysgen_all_sections(records, base_dir, gstin_folder)
    build_sysgen_validation_sheet(ws4, records, sysgen_data, gstin=gstin, fy_label=fy_label)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        save_export(wb, out, 'conso', names=(company_name(trade_name, legal_name if legal_name != gstin else ""),), periods=(record.period_code for record in records), folder=gstin_folder, base_dir=base_dir)
    except OSError:
        out.unlink(missing_ok=True)
        raise
    return out
