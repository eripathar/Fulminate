"""
gstr3b_sysgen_validation.py
---------------------------
Sheet 4 builder: "3B SysGen Validation" — compares system-generated PDF values vs filed JSON.

Layout: 2 label columns (Particulars + Source/Row) + 4 tax columns per period (IGST/CGST/SGST/Cess).
Coverage: 6 ITC sections (4A1, 4A3, 4A4, 4A5, 4B1, 4C).

Public API:
    build_sysgen_validation_sheet(ws, records, sysgen_data, *, gstin, fy_label) -> None
"""

from __future__ import annotations

from typing import Dict, List, Optional
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, PatternFill, Font
from openpyxl.utils import get_column_letter

from Application.processing.parsers.gstr3bjson_full import GSTR3BRecord
from Application.processing.parsers.gstr3bpdf_sections import Sysgen3BAllSections


# ---------------------------------------------------------------------------
# Color palette
# ---------------------------------------------------------------------------

C_FILL_ROW_A    = PatternFill(start_color="D9E8FF", end_color="D9E8FF", fill_type="solid")  # Light blue
C_FILL_ROW_B    = PatternFill(start_color="FFE8D9", end_color="FFE8D9", fill_type="solid")  # Light orange
C_FILL_ROW_D    = PatternFill(start_color="D9F0D9", end_color="D9F0D9", fill_type="solid")  # Light green
C_FILL_FILED    = PatternFill(start_color="FFF3CD", end_color="FFF3CD", fill_type="solid")  # Yellow
C_FILL_MATCH    = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")  # Green
C_FILL_MISMATCH = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")  # Red
C_FILL_SECTION  = PatternFill(start_color="EEF2F7", end_color="EEF2F7", fill_type="solid")  # Light grey
C_FILL_NOTGEN   = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")  # Very light grey

C_DARK_TEXT = "1F1F1F"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fill_for_row_type(row_type: str) -> PatternFill:
    """Return appropriate fill color for row type."""
    if row_type == "row_a":
        return C_FILL_ROW_A
    elif row_type in ("row_b", "row_c"):
        return C_FILL_ROW_B
    elif row_type == "row_d":
        return C_FILL_ROW_D
    elif row_type == "filed":
        return C_FILL_FILED
    elif row_type == "notgen":
        return C_FILL_NOTGEN
    return PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")


def _fill_for_diff(diff: Optional[float]) -> PatternFill:
    """Return green fill if diff is 0, red if non-zero, white if None."""
    if diff is None:
        return PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    if abs(diff) < 0.01:
        return C_FILL_MATCH
    return C_FILL_MISMATCH


def _cell_value(value: Optional[float]) -> str:
    """Format cell value."""
    if value is None:
        return ""
    if abs(value) < 0.01:
        return "0.00"
    return f"{value:,.2f}"


def _format_period(period_code: str) -> str:
    """Convert MMYYYY to friendly format (e.g., Jan 2026)."""
    months = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    mm = period_code[:2]
    yy = period_code[2:4]
    month_name = months[int(mm)] if int(mm) <= 12 else mm
    return f"{month_name} 20{yy}"


def _period_sort_key(period_code: str) -> tuple:
    """Sort key for MMYYYY periods (April -> March fiscal year order)."""
    mm = int(period_code[:2])
    yy = period_code[2:]
    # Fiscal year: April=1, May=2, ..., March=12
    fy_month = mm - 3 if mm >= 4 else mm + 9
    return (yy, fy_month)


def _section_header_row(ws, row: int, total_cols: int, label: str) -> None:
    """Insert a section header row (merged, grey, bold)."""
    cell = ws.cell(row, 1)
    cell.value = label
    ws.merge_cells(f"A{row}:{get_column_letter(total_cols)}{row}")
    cell.font = Font(bold=True, size=10, color=C_DARK_TEXT)
    cell.alignment = Alignment(horizontal="left", vertical="center")
    cell.fill = C_FILL_SECTION
    ws.row_dimensions[row].height = 14


# ---------------------------------------------------------------------------
# Sheet builder
# ---------------------------------------------------------------------------

def build_sysgen_validation_sheet(
    ws,
    records: List[GSTR3BRecord],
    sysgen_data: Dict[str, Optional[Sysgen3BAllSections]],
    *,
    gstin: str,
    fy_label: str,
) -> None:
    """
    Build Sheet 4: "3B SysGen Validation" with period-wise tax breakdown.

    Args:
        ws: Openpyxl worksheet
        records: List of parsed GSTR3BRecord (one per month)
        sysgen_data: Dict[period_code] -> Sysgen3BAllSections | None
        gstin: GSTIN string
        fy_label: FY label (e.g., "2025-26")
    """
    # Sort periods in order (April -> March)
    periods = sorted([r.period_code for r in records], key=_period_sort_key)
    n_periods = len(periods)
    total_cols = 2 + (n_periods * 4)  # A: Particulars, B: Source, C+: IGST/CGST/SGST/Cess × n

    # Set column widths
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 18
    for i in range(3, total_cols + 2):
        ws.column_dimensions[get_column_letter(i)].width = 15

    # --- Row 1: Title ---
    title_cell = ws.cell(1, 1)
    title_cell.value = f"GSTR-3B Validation — SysGen vs Filed | GSTIN: {gstin} | FY {fy_label}"
    ws.merge_cells(f"A1:{get_column_letter(total_cols + 1)}1")
    title_cell.font = Font(bold=True, size=11, color=C_DARK_TEXT)
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 20

    # --- Row 2: Blank spacer ---
    ws.row_dimensions[2].height = 6

    # --- Row 3: Period headers (merged 4 columns per period) ---
    col = 3
    for period_code in periods:
        period_label = _format_period(period_code)
        cell = ws.cell(3, col)
        cell.value = period_label
        ws.merge_cells(f"{get_column_letter(col)}3:{get_column_letter(col + 3)}3")
        cell.font = Font(bold=True, size=10, color=C_DARK_TEXT)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[3].height = 16
        col += 4

    # --- Row 4: Tax sub-headers ---
    ws.cell(4, 1).value = "Particulars"
    ws.cell(4, 2).value = "Source / Row"
    col = 3
    for _ in periods:
        ws.cell(4, col).value = "IGST"
        ws.cell(4, col + 1).value = "CGST"
        ws.cell(4, col + 2).value = "SGST"
        ws.cell(4, col + 3).value = "Cess"
        col += 4
    for c in range(1, total_cols + 2):
        cell = ws.cell(4, c)
        cell.font = Font(bold=True, size=9, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.fill = PatternFill(start_color="1F3A70", end_color="1F3A70", fill_type="solid")
    ws.row_dimensions[4].height = 14

    # --- Row 5: Blank spacer ---
    ws.row_dimensions[5].height = 4

    # Freeze panes at C6
    ws.freeze_panes = "C6"

    # Build validation rows starting at row 6
    r = 6

    # Helper to build a row with values across periods
    def _build_row(label: str, source: str, get_values, row_type: str = "normal") -> None:
        nonlocal r
        fill = _fill_for_row_type(row_type)
        ws.cell(r, 1).value = label
        ws.cell(r, 1).fill = fill
        ws.cell(r, 1).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.cell(r, 2).value = source
        ws.cell(r, 2).fill = fill
        ws.cell(r, 2).alignment = Alignment(horizontal="left", vertical="center")

        col = 3
        for period_code in periods:
            values = get_values(period_code)
            for tax_head in ["IGST", "CGST", "SGST", "Cess"]:
                val = values.get(tax_head) if values else None
                cell = ws.cell(r, col)
                cell.value = _cell_value(val)
                cell.fill = fill
                cell.alignment = Alignment(horizontal="right", vertical="center")
                cell.number_format = '#,##0.00'
                col += 1
        ws.row_dimensions[r].height = 14
        r += 1

    def _build_diff_row(label: str, get_diff_values) -> None:
        nonlocal r
        ws.cell(r, 1).value = label
        ws.cell(r, 1).alignment = Alignment(horizontal="left", vertical="center")
        ws.cell(r, 2).value = "Δ"
        ws.cell(r, 2).alignment = Alignment(horizontal="left", vertical="center")

        col = 3
        for period_code in periods:
            diffs = get_diff_values(period_code)
            for tax_head in ["IGST", "CGST", "SGST", "Cess"]:
                diff = diffs.get(tax_head) if diffs else None
                cell = ws.cell(r, col)
                cell.value = _cell_value(diff) if diff is not None else None
                if diff is None:
                    cell.comment = Comment("Not validated. A comparison figure is unavailable or not applicable.", "Fulminate")
                cell.fill = _fill_for_diff(diff)
                cell.alignment = Alignment(horizontal="right", vertical="center")
                cell.number_format = '#,##0.00'
                col += 1
        ws.row_dimensions[r].height = 14
        r += 1

    def _blank_row() -> None:
        nonlocal r
        ws.row_dimensions[r].height = 8
        r += 1

    # --- Section 4A(5): All Other ITC ---
    _section_header_row(ws, r, total_cols + 1, "TABLE 4A(5) — All Other ITC")
    r += 1

    def get_4a5_a(period_code):
        return sysgen_data.get(period_code).itc_4a5_a if sysgen_data.get(period_code) else None

    def get_4a5_b(period_code):
        return sysgen_data.get(period_code).itc_4a5_b if sysgen_data.get(period_code) else None

    def get_4a5_c(period_code):
        return sysgen_data.get(period_code).itc_4a5_c if sysgen_data.get(period_code) else None

    def get_4a5_d(period_code):
        return sysgen_data.get(period_code).itc_4a5_d if sysgen_data.get(period_code) else None

    def get_filed_4a5(period_code):
        rec = next((r for r in records if r.period_code == period_code), None)
        if rec and rec.t4a5_igst is not None:
            return {
                "IGST": rec.t4a5_igst,
                "CGST": rec.t4a5_cgst or 0,
                "SGST": rec.t4a5_sgst or 0,
                "Cess": rec.t4a5_cess or 0,
            }
        return None

    _build_row("4A(5) — Row A [Gross ITC]", "3_Part A_I", get_4a5_a, "row_a")
    _build_row("4A(5) — Row B [Credit Notes −]", "3_Part B_I", get_4a5_b, "row_b")
    _build_row("4A(5) — Row C [Not Available −]", "4_Part B_I", get_4a5_c, "row_b")
    _build_row("4A(5) — Row D [Net SysGen]", "SysGen Net", get_4a5_d, "row_d")
    _build_row("4A(5) — Filed 3B", "Filed 3B", get_filed_4a5, "filed")

    def get_4a5_diff(period_code):
        filed = get_filed_4a5(period_code)
        sysgen_d = get_4a5_d(period_code)
        if filed and sysgen_d:
            return {tax: amount - sysgen_d[tax] for tax, amount in filed.items() if tax in sysgen_d}
        return None

    _build_diff_row("4A(5) — Difference [Filed − SysGen D]", get_4a5_diff)
    _blank_row()

    # --- Section 4A(1): Import of Goods ---
    _section_header_row(ws, r, total_cols + 1, "TABLE 4A(1) — Import of Goods (IGST only)")
    r += 1

    def get_4a1(period_code):
        return sysgen_data.get(period_code).itc_4a1 if sysgen_data.get(period_code) else None

    def get_filed_4a1(period_code):
        rec = next((r for r in records if r.period_code == period_code), None)
        if rec and rec.t4a1_igst is not None:
            return {
                "IGST": rec.t4a1_igst,
                "CGST": rec.t4a1_cgst or 0,
                "SGST": rec.t4a1_sgst or 0,
                "Cess": rec.t4a1_cess or 0,
            }
        return None

    _build_row("4A(1) — SysGen", "3_Part A_IV", get_4a1, "row_a")
    _build_row("4A(1) — Filed 3B", "Filed 3B", get_filed_4a1, "filed")

    def get_4a1_diff(period_code):
        filed = get_filed_4a1(period_code)
        sysgen = get_4a1(period_code)
        if filed and sysgen:
            return {tax: amount - sysgen[tax] for tax, amount in filed.items() if tax in sysgen}
        return None

    _build_diff_row("4A(1) — Difference [Filed − SysGen]", get_4a1_diff)
    _blank_row()

    # --- Section 4A(3): RCM ---
    _section_header_row(ws, r, total_cols + 1, "TABLE 4A(3) — RCM / Reverse Charge")
    r += 1

    def get_4a3_a(period_code):
        return sysgen_data.get(period_code).itc_4a3_a if sysgen_data.get(period_code) else None

    def get_4a3_b(period_code):
        return sysgen_data.get(period_code).itc_4a3_b if sysgen_data.get(period_code) else None

    def get_4a3_c(period_code):
        return sysgen_data.get(period_code).itc_4a3_c if sysgen_data.get(period_code) else None

    def get_4a3_d(period_code):
        return sysgen_data.get(period_code).itc_4a3_d if sysgen_data.get(period_code) else None

    def get_filed_4a3(period_code):
        rec = next((r for r in records if r.period_code == period_code), None)
        if rec and rec.t4a3_igst is not None:
            return {
                "IGST": rec.t4a3_igst,
                "CGST": rec.t4a3_cgst or 0,
                "SGST": rec.t4a3_sgst or 0,
                "Cess": rec.t4a3_cess or 0,
            }
        return None

    _build_row("4A(3) — Row A [Gross RCM]", "3_Part A_III", get_4a3_a, "row_a")
    _build_row("4A(3) — Row B [Credit Notes −]", "3_Part B_I", get_4a3_b, "row_b")
    _build_row("4A(3) — Row C [Not Available −]", "4_Part B_I", get_4a3_c, "row_b")
    _build_row("4A(3) — Row D [Net SysGen]", "SysGen Net", get_4a3_d, "row_d")
    _build_row("4A(3) — Filed 3B", "Filed 3B", get_filed_4a3, "filed")

    def get_4a3_diff(period_code):
        filed = get_filed_4a3(period_code)
        sysgen_d = get_4a3_d(period_code)
        if filed and sysgen_d:
            return {tax: amount - sysgen_d[tax] for tax, amount in filed.items() if tax in sysgen_d}
        return None

    _build_diff_row("4A(3) — Difference [Filed − SysGen D]", get_4a3_diff)
    _blank_row()

    # --- Section 4A(4): ISD ---
    _section_header_row(ws, r, total_cols + 1, "TABLE 4A(4) — ISD / Input Service Distributor")
    r += 1

    def get_4a4_a(period_code):
        return sysgen_data.get(period_code).itc_4a4_a if sysgen_data.get(period_code) else None

    def get_4a4_b(period_code):
        return sysgen_data.get(period_code).itc_4a4_b if sysgen_data.get(period_code) else None

    def get_4a4_c(period_code):
        return sysgen_data.get(period_code).itc_4a4_c if sysgen_data.get(period_code) else None

    def get_4a4_d(period_code):
        return sysgen_data.get(period_code).itc_4a4_d if sysgen_data.get(period_code) else None

    def get_filed_4a4(period_code):
        rec = next((r for r in records if r.period_code == period_code), None)
        if rec and rec.t4a4_igst is not None:
            return {
                "IGST": rec.t4a4_igst,
                "CGST": rec.t4a4_cgst or 0,
                "SGST": rec.t4a4_sgst or 0,
                "Cess": rec.t4a4_cess or 0,
            }
        return None

    _build_row("4A(4) — Row A [ISD Gross]", "3_Part A_II", get_4a4_a, "row_a")
    _build_row("4A(4) — Row B [Deduction −]", "3_Part B_I", get_4a4_b, "row_b")
    _build_row("4A(4) — Row C [Not Available −]", "4_Part B_I", get_4a4_c, "row_b")
    _build_row("4A(4) — Row D [Net SysGen]", "SysGen Net", get_4a4_d, "row_d")
    _build_row("4A(4) — Filed 3B", "Filed 3B", get_filed_4a4, "filed")

    def get_4a4_diff(period_code):
        filed = get_filed_4a4(period_code)
        sysgen_d = get_4a4_d(period_code)
        if filed and sysgen_d:
            return {tax: amount - sysgen_d[tax] for tax, amount in filed.items() if tax in sysgen_d}
        return None

    _build_diff_row("4A(4) — Difference [Filed − SysGen D]", get_4a4_diff)
    _blank_row()

    # --- Section 4B(1): ITC Reversed ---
    _section_header_row(ws, r, total_cols + 1, "TABLE 4B(1) — ITC Reversed [⚠ SysGen Not Generated]")
    r += 1

    def get_filed_4b1(period_code):
        rec = next((r for r in records if r.period_code == period_code), None)
        if rec and rec.t4b1_igst is not None:
            return {
                "IGST": rec.t4b1_igst,
                "CGST": rec.t4b1_cgst or 0,
                "SGST": rec.t4b1_sgst or 0,
                "Cess": rec.t4b1_cess or 0,
            }
        return None

    ws.cell(r, 1).value = "4B(1) — SysGen"
    ws.cell(r, 2).value = "Not Generated"
    ws.cell(r, 1).fill = C_FILL_NOTGEN
    ws.cell(r, 2).fill = C_FILL_NOTGEN
    col = 3
    for _ in periods:
        for _ in range(4):
            cell = ws.cell(r, col)
            cell.value = "—"
            cell.fill = C_FILL_NOTGEN
            cell.alignment = Alignment(horizontal="center", vertical="center")
            col += 1
    ws.row_dimensions[r].height = 14
    r += 1

    _build_row("4B(1) — Filed 3B", "Filed 3B", get_filed_4b1, "filed")
    _blank_row()

    # --- Section 4C: Net ITC ---
    _section_header_row(ws, r, total_cols + 1, "TABLE 4C — Net ITC Available [⚠ SysGen partial]")
    r += 1

    def get_sysgen_4c(period_code):
        sysgen = sysgen_data.get(period_code)
        if not sysgen:
            return None
        components = (sysgen.itc_4a1, sysgen.itc_4a3_d, sysgen.itc_4a4_d, sysgen.itc_4a5_d)
        if any(component is None for component in components):
            return None
        imported, *domestic = components
        return {tax: imported.get(tax, 0) + sum(component[tax] for component in domestic)
                for tax in ("IGST", "CGST", "SGST", "Cess") if all(tax in component for component in domestic)}

    def get_filed_4c(period_code):
        rec = next((r for r in records if r.period_code == period_code), None)
        if rec and rec.t4c_igst is not None:
            return {
                "IGST": rec.t4c_igst,
                "CGST": rec.t4c_cgst or 0,
                "SGST": rec.t4c_sgst or 0,
                "Cess": rec.t4c_cess or 0,
            }
        return None

    _build_row("4C — SysGen (sum of 4A)", "SysGen", get_sysgen_4c, "row_d")
    _build_row("4C — Filed Net ITC", "Filed 3B", get_filed_4c, "filed")

    def get_4c_diff(period_code):
        filed = get_filed_4c(period_code)
        sysgen = get_sysgen_4c(period_code)
        if filed and sysgen:
            return {tax: amount - sysgen[tax] for tax, amount in filed.items() if tax in sysgen}
        return None

    _build_diff_row("4C — Difference [Filed − SysGen]", get_4c_diff)
