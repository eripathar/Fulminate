"""Create the five-sheet GSTR-1 PDF versus filed GSTR-3B workbook."""

from __future__ import annotations
from Application.excel_metadata import save_export
from Application.business_rules.period_rules import format_period_segments
from Application.processing.exporters.reco.summary_header import summary_identity
from Application.processing.source_files.xlsx_workbook import staged_export_workbook

from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties

from .pdf_mapping import COMPONENTS

HEADS = (("Taxable", "value", "txval"), ("IGST", "igst", "igst"),
         ("CGST", "cgst", "cgst"), ("SGST", "sgst", "sgst"),
         ("Cess", "cess", "cess"))
SECTIONS = (("3.1(a)", "Taxable outward", "t31a", (0, 1, 2, 3, 4)),
            ("3.1(b)", "Zero rated", "t31b", (0, 1, 4)),
            ("3.1(c)", "Nil / exempt", "t31c", (0,)),
            ("3.1(e)", "Non-GST", "t31e", (0,)),
            ("3.1.1(i)", "ECO paying tax", "t311i", (0, 1, 2, 3, 4)),
            ("3.1.1(ii)", "Supplier via ECO", "t311ii", (0,)))


def _period_label(period: str) -> str:
    return datetime.strptime(period, "%m%Y").strftime("%b-%y")


def _guarded_sum(cells: list[str], signs: list[int] | None = None) -> str:
    if not cells:
        return '=NA()'
    terms = [f"{'' if sign > 0 else '-'}{cell}" for cell, sign in zip(cells, signs or [1] * len(cells))]
    return f'=IF(COUNT({",".join(cells)})={len(cells)},{"+".join(terms).replace("+-", "-")},NA())'


def _reference(sheet: str, col: int, row: int) -> str:
    return f"'{sheet}'!{get_column_letter(col)}{row}"


def write_pdf_reco_workbook(path: Path, periods: list[str], one: dict, three_b: dict, export_metadata: dict | None = None, *, stop_callback=None) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    expected = ("GSTR 3B Conso", "GSTR 1 Conso", "Reco Cols - Formula", "Reco Rows - Formula", "Quick Ref - Rows")
    for name in expected:
        wb.create_sheet(name)
    wb.calculation = CalcProperties(calcMode="auto", fullCalcOnLoad=True, forceFullCalc=True)
    b, g, cols, rows, quick = wb.worksheets
    for sheet in (b, g, rows):
        sheet.append([sheet.title, "GSTR-1A excluded. #N/A means missing, unreadable, ambiguous or unallocatable data."])
        sheet.append(["Section", "Particulars", *map(_period_label, periods), "Period total"])
        sheet.freeze_panes = "C3"

    b_rows: dict[tuple[str, str], int] = {}
    for section, label, prefix, indexes in SECTIONS:
        for idx in indexes:
            head, _, field = HEADS[idx]
            row = b.max_row + 1
            b_rows[(section, head)] = row
            b.append([section, f"{label} | {head}"])
            for i, period in enumerate(periods, 3):
                record = three_b.get(period)
                value = record.get(f"{prefix}_{field}") if record else None
                b.cell(row, i, value if value is not None else "=NA()")

    component_rows: dict[tuple[str, str], int] = {}
    for component in COMPONENTS:
        for head, field, _ in HEADS:
            if field not in component.applicable:
                continue
            row = g.max_row + 1
            component_rows[(component.key, head)] = row
            g.append([component.key, f"{component.label} | {head}"])
            for i, period in enumerate(periods, 3):
                value = one.get(period, {}).get(component.key, {}).get(field)
                g.cell(row, i, value if value is not None else "=NA()")

    bridge: dict[tuple[str, str], int] = {}
    for section, label, _prefix, indexes in SECTIONS:
        for idx in indexes:
            head, field, _ = HEADS[idx]
            row = g.max_row + 1
            bridge[(section, head)] = row
            g.append([section, f"{label} | {head}"])
            selected = [c for c in COMPONENTS if c.section == section and field in c.applicable]
            for i in range(3, 3 + len(periods)):
                refs = [f"{get_column_letter(i)}{component_rows[(c.key, head)]}" for c in selected]
                g.cell(row, i, _guarded_sum(refs, [c.sign for c in selected]))

    for sheet in (b, g):
        total_col = 3 + len(periods)
        for row in range(3, sheet.max_row + 1):
            cells = [f"{get_column_letter(i)}{row}" for i in range(3, total_col)]
            sheet.cell(row, total_col, _guarded_sum(cells))

    # Both reconciliation views reference the same input and bridge cells.
    lines = [(section, label, HEADS[idx][0]) for section, label, _, indexes in SECTIONS for idx in indexes]
    for category in ("GSTR-3B", "GSTR-1", "Difference"):
        for section, label, head in lines:
            row = rows.max_row + 1
            rows.append([category, f"{section} {label} | {head}"])
            for i in range(3, 4 + len(periods)):
                left = _reference(b.title, i, b_rows[(section, head)])
                right = _reference(g.title, i, bridge[(section, head)])
                formula = f"={left}" if category == "GSTR-3B" else f"={right}" if category == "GSTR-1" else f"=IF(AND(ISNUMBER({left}),ISNUMBER({right})),{left}-{right},NA())"
                rows.cell(row, i, formula)

    cols.append(["GSTR-1 vs GSTR-3B", "Difference = 3B minus GSTR-1"])
    cols.append(["Return", "Section / particulars", *[x for p in periods for x in [_period_label(p)] + [None] * 4]])
    cols.append([None, None, *[h for _ in periods for h, _, _ in HEADS]])
    cols.freeze_panes = "C4"
    for category in ("GSTR-3B", "GSTR-1", "Difference"):
        for section, label, _prefix, indexes in SECTIONS:
            row = cols.max_row + 1
            cols.append([category, f"{section} {label}"])
            for pi in range(len(periods)):
                for idx in indexes:
                    head = HEADS[idx][0]
                    left = _reference(b.title, pi + 3, b_rows[(section, head)])
                    right = _reference(g.title, pi + 3, bridge[(section, head)])
                    formula = f"={left}" if category == "GSTR-3B" else f"={right}" if category == "GSTR-1" else f"=IF(AND(ISNUMBER({left}),ISNUMBER({right})),{left}-{right},NA())"
                    cols.cell(row, 3 + pi * len(HEADS) + idx, formula)

    quick.append(["Period", "Return", "3B mapping", *[h for h, _, _ in HEADS], "Total tax"])
    quick.freeze_panes = "D2"
    for pi, period in enumerate(periods):
        for section, label, _prefix, indexes in SECTIONS:
            for category in ("GSTR-1", "GSTR-3B", "Difference"):
                row = quick.max_row + 1
                quick.append([_period_label(period), category, f"{section} {label}"])
                for idx in indexes:
                    head = HEADS[idx][0]
                    left = _reference(b.title, pi + 3, b_rows[(section, head)])
                    right = _reference(g.title, pi + 3, bridge[(section, head)])
                    quick.cell(row, 4 + idx, f"={left}" if category == "GSTR-3B" else f"={right}" if category == "GSTR-1" else f"=IF(AND(ISNUMBER({left}),ISNUMBER({right})),{left}-{right},NA())")
                tax_cells = [f"{get_column_letter(4 + idx)}{row}" for idx in indexes if idx != 0]
                if tax_cells:
                    quick.cell(row, 9, _guarded_sum(tax_cells))

    for sheet in wb.worksheets:
        sheet.column_dimensions["A"].width = 20
        sheet.column_dimensions["B"].width = 44
        for i in range(3, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(i)].width = 17
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="25515A")
            cell.alignment = Alignment(vertical="center")
        for row in sheet.iter_rows(min_row=2, min_col=3):
            for cell in row:
                cell.number_format = '#,##0.00;[Red](#,##0.00);0.00'
    path.parent.mkdir(parents=True, exist_ok=True)
    if (identity := summary_identity(export_metadata)) is not None:
        rows.merge_cells(start_row=1, start_column=2, end_row=1, end_column=rows.max_column)
        rows["B1"] = (
            f"Company: {identity.display_name or 'unavailable'} | GSTIN {identity.gstin or 'unavailable'}"
            f" | Reconciliation period {format_period_segments(periods)}\n{rows['B1'].value}"
        )
        rows["B1"].alignment = Alignment(wrap_text=True, vertical="center")
        rows.row_dimensions[1].height = 60
    with staged_export_workbook(path, expected_sheets=expected, stop_callback=stop_callback) as staged:
        save_export(wb, staged, 'reco', periods=periods, **(export_metadata or {}))
