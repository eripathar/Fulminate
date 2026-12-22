"""
gstr3b_exporter_form.py
------------------------
Builds Sheet 1 ("3B Form Summary") for the GSTR-3B Excel export.
Contains only _build_form_summary_sheet(); all other sheets are in gstr3b_exporter.py.
"""

from __future__ import annotations

from typing import List

from openpyxl.utils import get_column_letter

from Application.processing.exporters.returns.gstr3b_exporter_styles import (
    C_HEADER_BG, C_SUBHEAD_BG, C_ROW_ALT, C_WHITE, C_DARK_TEXT,
    _Sheet, _section_row, _col_headers, _data_row, _blank_row,
    _build_columns, _by_code, _vals, _vals_many,
)
from Application.processing.parsers.gstr3bjson_full import GSTR3BRecord


def _build_form_summary_sheet(ws, records: List[GSTR3BRecord],
                               legal_name: str, gstin: str,
                               trade_name: str, fy_label: str) -> None:
    sh   = _Sheet(ws)
    cols = _build_columns(records)
    rbc  = _by_code(records)
    n    = len(cols)
    TC   = n + 2

    ws.column_dimensions["A"].width = 58
    for i in range(2, n + 3):
        ws.column_dimensions[get_column_letter(i)].width = 15

    # Title block (rows 1–4)
    sh.merge(1, 1, 1, TC, legal_name.upper(),
             bold=True, font_size=13, fg=C_HEADER_BG, font_color=C_DARK_TEXT, align="center")
    ws.row_dimensions[1].height = 24
    sh.merge(2, 1, 2, 2, "GSTIN", bold=True, fg=C_SUBHEAD_BG, align="left")
    sh.cell(2, 3, gstin, bold=True, fg=C_SUBHEAD_BG)
    sh.merge(2, TC - 1, 2, TC, f"FY: {fy_label}", bold=True, fg=C_SUBHEAD_BG, align="right")
    sh.merge(3, 1, 3, TC,
             f"GSTR-3B Summary Report  |  Trade Name: {trade_name}",
             fg=C_ROW_ALT, align="center", font_size=10)
    ws.row_dimensions[3].height = 14
    sh.merge(4, 1, 4, TC, None, fg=C_WHITE, border=False)
    ws.row_dimensions[4].height = 6

    # Row 5: column headers; data starts row 6 → freeze at B6
    _col_headers(sh, 5, cols)
    r = 6

    # ── 3.1 ──────────────────────────────────────────────────────────────
    _section_row(sh, r, n,
        "3.1  Details of Outward Supplies and Inward Supplies Liable to Reverse Charge", 1); r += 1

    _section_row(sh, r, n, "Taxable Value", 3); r += 1
    _data_row(sh, r, "(a) Outward Taxable Supplies (other than zero rated, nil rated & exempted)",
              _vals(rbc, cols, "t31a_txval"), 1); r += 1
    _data_row(sh, r, "(b) Outward Taxable Supplies (Zero Rated)",
              _vals(rbc, cols, "t31b_txval"), 1); r += 1
    _data_row(sh, r, "(c) Other Outward Supplies (Nil Rated, Exempted)",
              _vals(rbc, cols, "t31c_txval"), 1); r += 1
    _data_row(sh, r, "(d) Inward Supplies (Liable to Reverse Charge)",
              _vals(rbc, cols, "t31d_txval"), 1); r += 1
    _data_row(sh, r, "(e) Non-GST Outward Supplies",
              _vals(rbc, cols, "t31e_txval"), 1); r += 1

    _section_row(sh, r, n, "[3.1(a)] Tax on Outward Supplies [Other Than RCM]", 2); r += 1
    for lbl, attr in [
        ("IGST on Outward Taxable Supply", "t31a_igst"),
        ("CGST on Outward Taxable Supply", "t31a_cgst"),
        ("SGST on Outward Taxable Supply", "t31a_sgst"),
        ("IGST on Zero Rated Supply",      "t31b_igst"),
        ("Cess on Zero Rated Supply",      "t31b_cess"),
        ("Cess on Outward Taxable",        "t31a_cess"),
    ]:
        _data_row(sh, r, lbl, _vals(rbc, cols, attr), 1); r += 1

    _section_row(sh, r, n, "[3.1(d)] Tax Payable Under Reverse Charge", 2); r += 1
    for lbl, attr in [("IGST", "t31d_igst"), ("CGST", "t31d_cgst"),
                       ("SGST", "t31d_sgst"), ("Cess", "t31d_cess")]:
        _data_row(sh, r, lbl, _vals(rbc, cols, attr), 1); r += 1
    _blank_row(sh, r, n); r += 1

    # ── 3.1.1 ────────────────────────────────────────────────────────────
    _section_row(sh, r, n,
        "3.1.1  Details of Supplies Notified u/s 9(5) — Electronic Commerce Operator", 1); r += 1
    _data_row(sh, r, "(i) Taxable Supplies — ECO pays tax [furnished by ECO]",
              _vals(rbc, cols, "t311i_txval"), 1); r += 1
    for lbl, attr in [("IGST", "t311i_igst"), ("CGST", "t311i_cgst"),
                       ("SGST", "t311i_sgst"), ("Cess", "t311i_cess")]:
        _data_row(sh, r, lbl, _vals(rbc, cols, attr), 2); r += 1
    _data_row(sh, r,
              "(ii) Taxable Supplies by Registered Person through ECO [furnished by registered person]",
              _vals(rbc, cols, "t311ii_txval"), 1); r += 1
    _blank_row(sh, r, n); r += 1

    # ── 3.2 ──────────────────────────────────────────────────────────────
    _section_row(sh, r, n,
        "3.2  Out of Supplies in 3.1(a) & 3.1.1(i) — Details of Inter-State Supplies Made", 1); r += 1
    for lbl, tv, ig in [
        ("Supplies to Unregistered Persons",        "t32_unreg_txval", "t32_unreg_igst"),
        ("Supplies to Composition Taxable Persons", "t32_comp_txval",  "t32_comp_igst"),
        ("Supplies to UIN Holders",                 "t32_uin_txval",   "t32_uin_igst"),
    ]:
        _section_row(sh, r, n, lbl, 2); r += 1
        _data_row(sh, r, "Taxable Value", _vals(rbc, cols, tv), 2); r += 1
        _data_row(sh, r, "IGST",          _vals(rbc, cols, ig), 2); r += 1
    _blank_row(sh, r, n); r += 1

    # ── 4 ────────────────────────────────────────────────────────────────
    _section_row(sh, r, n, "4.  Eligible ITC", 1); r += 1

    _section_row(sh, r, n, "A.  ITC Available (whether in full or part)", 2); r += 1
    for lbl, pfx in [
        ("(1) Import of Goods",                                          "t4a1"),
        ("(2) Import of Services",                                       "t4a2"),
        ("(3) Inward Supplies Liable to RCM (other than 1 & 2 above)",  "t4a3"),
        ("(4) Inward Supplies from ISD",                                 "t4a4"),
        ("(5) All Other ITC",                                            "t4a5"),
    ]:
        _section_row(sh, r, n, "  " + lbl, 3); r += 1
        for head in ["igst", "cgst", "sgst", "cess"]:
            _data_row(sh, r, f"  {head.upper()}", _vals(rbc, cols, f"{pfx}_{head}"), 2); r += 1
    _data_row(sh, r, "Total ITC Available [A]",
              _vals_many(rbc, cols, "t4a_tot_igst", "t4a_tot_cgst", "t4a_tot_sgst", "t4a_tot_cess"),
              is_total=True); r += 1
    _blank_row(sh, r, n); r += 1

    _section_row(sh, r, n, "B.  ITC Reversed", 2); r += 1
    for lbl, pfx in [
        ("(1) As per Rules 38, 42 & 43 of CGST Rules and Section 17(5)", "t4b1"),
        ("(2) Others",                                                     "t4b2"),
    ]:
        _section_row(sh, r, n, "  " + lbl, 3); r += 1
        for head in ["igst", "cgst", "sgst", "cess"]:
            _data_row(sh, r, f"  {head.upper()}", _vals(rbc, cols, f"{pfx}_{head}"), 2); r += 1
    _data_row(sh, r, "Total ITC Reversed [B]",
              _vals_many(rbc, cols, "t4b_tot_igst", "t4b_tot_cgst", "t4b_tot_sgst", "t4b_tot_cess"),
              is_total=True); r += 1
    _blank_row(sh, r, n); r += 1

    _section_row(sh, r, n, "C.  Net ITC Available (A − B)", 2); r += 1
    for head, attr in [("IGST", "t4c_igst"), ("CGST", "t4c_cgst"),
                        ("SGST", "t4c_sgst"), ("Cess", "t4c_cess")]:
        _data_row(sh, r, head, _vals(rbc, cols, attr), 2); r += 1
    _blank_row(sh, r, n); r += 1

    _section_row(sh, r, n, "D.  Other Details / Ineligible ITC", 2); r += 1
    for lbl, pfx in [
        ("(1) ITC Reclaimed (reversed under 4(B)(2) in earlier period)", "t4d1"),
        ("(2) Ineligible ITC under Section 16(4) & ITC Restricted due to PoS Rules", "t4d2"),
    ]:
        _section_row(sh, r, n, "  " + lbl, 3); r += 1
        for head in ["igst", "cgst", "sgst", "cess"]:
            _data_row(sh, r, f"  {head.upper()}", _vals(rbc, cols, f"{pfx}_{head}"), 2); r += 1
    _blank_row(sh, r, n); r += 1

    # ── 5 ────────────────────────────────────────────────────────────────
    _section_row(sh, r, n,
        "5.  Values of Exempt, Nil-Rated and Non-GST Inward Supplies", 1); r += 1
    for lbl, attr in [
        ("From Composition Scheme / Exempt / Nil Rated Supply [Inter-State]", "t5_exempt_inter"),
        ("From Composition Scheme / Exempt / Nil Rated Supply [Intra-State]", "t5_exempt_intra"),
        ("Non-GST Supply [Inter-State]",                                      "t5_nongst_inter"),
        ("Non-GST Supply [Intra-State]",                                      "t5_nongst_intra"),
    ]:
        _data_row(sh, r, lbl, _vals(rbc, cols, attr), 1); r += 1
    _blank_row(sh, r, n); r += 1

    # ── 5.1 ──────────────────────────────────────────────────────────────
    _section_row(sh, r, n, "5.1  Interest and Late Fee for Previous Tax Period", 1); r += 1
    _section_row(sh, r, n, "Interest Paid", 2); r += 1
    for h, a in [("IGST", "t51_intr_igst"), ("CGST", "t51_intr_cgst"),
                  ("SGST", "t51_intr_sgst"), ("Cess", "t51_intr_cess")]:
        _data_row(sh, r, h, _vals(rbc, cols, a), 2); r += 1
    _section_row(sh, r, n, "Late Fee Paid (CGST & SGST only)", 2); r += 1
    for h, a in [("CGST", "t51_ltfee_cgst"), ("SGST", "t51_ltfee_sgst")]:
        _data_row(sh, r, h, _vals(rbc, cols, a), 2); r += 1
    _blank_row(sh, r, n); r += 1

    # ── 6.1 ──────────────────────────────────────────────────────────────
    _section_row(sh, r, n, "6.1  Payment of Tax", 1); r += 1
    for sec_lbl, sec in [
        ("(A) Other Than Reverse Charge", "a"),
        ("(B) Reverse Charge and Supplies Made u/s 9(5)", "b"),
    ]:
        _section_row(sh, r, n, sec_lbl, 2); r += 1
        _section_row(sh, r, n, "  Tax Payable", 3); r += 1
        for h in ["igst", "cgst", "sgst", "cess"]:
            _data_row(sh, r, h.upper(), _vals(rbc, cols, f"t61{sec}_{h}_payable"), 2); r += 1

        _section_row(sh, r, n, "  ITC Cross-Utilisation", 3); r += 1
        xutil = [
            ("IGST Liability — paid by IGST Credit", f"t61{sec}_igst_by_igst"),
            ("IGST Liability — paid by CGST Credit", f"t61{sec}_igst_by_cgst") if sec == "a" else None,
            ("IGST Liability — paid by SGST Credit", f"t61{sec}_igst_by_sgst") if sec == "a" else None,
            ("CGST Liability — paid by IGST Credit", f"t61{sec}_cgst_by_igst"),
            ("CGST Liability — paid by CGST Credit", f"t61{sec}_cgst_by_cgst"),
            ("SGST Liability — paid by IGST Credit", f"t61{sec}_sgst_by_igst"),
            ("SGST Liability — paid by SGST Credit", f"t61{sec}_sgst_by_sgst"),
            ("Cess  Liability — paid by Cess Credit", f"t61{sec}_cess_by_cess"),
        ]
        for item in xutil:
            if item is None:
                continue
            lbl, attr = item
            _data_row(sh, r, lbl, _vals(rbc, cols, attr), 2); r += 1

        _section_row(sh, r, n, "  Tax Paid in Cash", 3); r += 1
        for h in ["igst", "cgst", "sgst", "cess"]:
            _data_row(sh, r, h.upper(), _vals(rbc, cols, f"t61{sec}_{h}_cash"), 2); r += 1

        _section_row(sh, r, n, "  Interest Paid in Cash", 3); r += 1
        for h in ["igst", "cgst", "sgst"]:
            _data_row(sh, r, h.upper(), _vals(rbc, cols, f"t61{sec}_{h}_intr"), 2); r += 1

        if sec == "a":
            _section_row(sh, r, n, "  Late Fee Paid in Cash (CGST & SGST)", 3); r += 1
            for h in ["cgst", "sgst"]:
                _data_row(sh, r, h.upper(), _vals(rbc, cols, f"t61a_{h}_ltfee"), 2); r += 1

        _blank_row(sh, r, n); r += 1

    ws.freeze_panes = "B6"
