"""Microsoft Excel COM output for standalone RCM self-invoices."""

from __future__ import annotations

from decimal import Decimal
import logging
import os
from pathlib import Path
import re
import tempfile
from typing import Mapping, Sequence


LOGGER = logging.getLogger("rcm_self_invoice")
INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
BASE_BLOCK_ROWS = 39
NAVY = 0x4D3217
PALE_BLUE = 0xF8F3EB
LIGHT_GREY = 0xFAF7F4
MUTED = 0x8B7865
WHITE = 0xFFFFFF


def start_excel():
    """Start an isolated, hidden Microsoft Excel instance."""
    try:
        import win32com.client
    except ImportError as exc:
        raise RuntimeError(
            "Excel output requires pywin32 and Microsoft Excel. "
            "Use --output-mode pdf-only --pdf-engine reportlab instead."
        ) from exc
    try:
        excel = win32com.client.DispatchEx("Excel.Application")
    except Exception as exc:
        raise RuntimeError(
            "Microsoft Excel could not be started. "
            "Use --output-mode pdf-only --pdf-engine reportlab instead."
        ) from exc
    excel.Visible = False
    excel.DisplayAlerts = False
    excel.ScreenUpdating = False
    return excel


def close_workbook(workbook) -> None:
    if workbook is None:
        return
    try:
        workbook.Close(SaveChanges=False)
    except Exception:
        LOGGER.exception("Excel workbook close failed.")


def quit_excel(excel) -> None:
    if excel is None:
        return
    try:
        excel.Quit()
    except Exception:
        LOGGER.exception("Excel Quit failed.")


def safe_sheet_name(value: object, used: set[str]) -> str:
    base = INVALID_SHEET_CHARS.sub("_", str(value or "Invoice")).strip("' ") or "Invoice"
    base = base[:31]
    candidate = base
    suffix = 2
    while candidate.lower() in used:
        marker = f"_{suffix}"
        candidate = f"{base[:31-len(marker)]}{marker}"
        suffix += 1
    used.add(candidate.lower())
    return candidate


def _number(value: object) -> float:
    return float(Decimal(str(value or 0)))


def _configure_page(sheet, last_row: int) -> None:
    sheet.PageSetup.PrintArea = f"$A$1:$H${last_row}"
    sheet.PageSetup.Orientation = 1  # xlPortrait
    sheet.PageSetup.PaperSize = 9  # xlPaperA4
    sheet.PageSetup.Zoom = False
    sheet.PageSetup.FitToPagesWide = 1
    sheet.PageSetup.FitToPagesTall = False
    sheet.PageSetup.CenterHorizontally = True
    sheet.PageSetup.LeftMargin = 18
    sheet.PageSetup.RightMargin = 18
    sheet.PageSetup.TopMargin = 18
    sheet.PageSetup.BottomMargin = 18


def _merge(sheet, address: str, value: object = ""):
    target = sheet.Range(address)
    target.Merge()
    target.Value = value
    return target


def _insert_image(sheet, path: Path | None, address: str) -> None:
    if not path:
        return
    target = sheet.Range(address)
    shape = sheet.Shapes.AddPicture(str(path), False, True, target.Left, target.Top, -1, -1)
    shape.LockAspectRatio = True
    scale = min(max(float(target.Width) - 6, 1) / float(shape.Width),
                max(float(target.Height) - 6, 1) / float(shape.Height), 1)
    shape.Width *= scale
    shape.Height *= scale
    shape.Left = float(target.Left) + (float(target.Width) - float(shape.Width)) / 2
    shape.Top = float(target.Top) + (float(target.Height) - float(shape.Height)) / 2


def _populate_invoice(
    sheet,
    invoice: Mapping[str, object],
    start_row: int,
    *,
    logo_path: Path | None,
    signature_path: Path | None,
) -> int:
    items = list(invoice.get("items", []) or [])
    item_rows = max(3, len(items))
    tax_start = start_row + 18 + item_rows
    total_row = tax_start + 6
    words_row = total_row + 1
    footer_start = words_row + 3
    last_row = footer_start + 5

    widths = (14, 8, 24, 10, 12, 11, 10, 16)
    for index, width in enumerate(widths, start=1):
        sheet.Columns(index).ColumnWidth = width
    for row in range(start_row, last_row + 1):
        sheet.Rows(row).RowHeight = 15
    sheet.Rows(start_row).RowHeight = 28.5
    sheet.Rows(start_row + 1).RowHeight = 18.75
    for row in range(start_row + 2, start_row + 14):
        sheet.Rows(row).RowHeight = 23

    _merge(sheet, f"A{start_row}:H{start_row}", "Tax Invoice")
    _merge(sheet, f"A{start_row+1}:H{start_row+1}", "(Self-generated tax Invoice under RCM)")
    sheet.Range(f"A{start_row}").Font.Bold = True
    sheet.Range(f"A{start_row}").Font.Size = 22
    sheet.Range(f"A{start_row}:H{start_row+1}").HorizontalAlignment = -4131

    _merge(sheet, f"A{start_row+2}:A{start_row+6}")
    heading_range = f"B{start_row+2}:D{start_row+6}"
    details_range = heading_range
    company_lines = "\n".join(invoice.get("company_address_lines", []) or [])
    company_details = (
        f"{invoice.get('form_heading')}\n{company_lines}\nState Name: {invoice.get('company_state')}, "
        f"Code: {invoice.get('company_state_code')}\nGSTIN/UIN: {invoice.get('company_gstin')}"
    )
    _merge(sheet, details_range, company_details)
    if logo_path:
        _insert_image(sheet, logo_path, f"A{start_row+2}:A{start_row+6}")
    sheet.Range(heading_range).Font.Bold = True

    labels = (
        ("Invoice No.", invoice.get("invoice_number")),
        ("Dated", invoice.get("invoice_date_display")),
        ("Place of Supply", f"{invoice.get('place_of_supply')}, Code: {invoice.get('place_of_supply_code')}"),
    )
    for offset, (label, value) in enumerate(labels):
        row = start_row + 2 + offset * 2
        end = row + 1 if offset < 2 else row
        label_cell = _merge(sheet, f"E{row}:F{end}", label)
        value_cell = sheet.Range(f"G{row}:H{end}")
        value_cell.Merge()
        value_cell.NumberFormat = "@"
        value_cell.Value2 = str(value or "")
        label_cell.Font.Bold = True
        value_cell.HorizontalAlignment = -4131  # xlLeft

    supplier_lines = "\n".join(invoice.get("supplier_address_lines", []) or [])
    supplier_rows = ["Supplier", invoice.get("supplier_name"),
                     *supplier_lines.split("\n")[:2],
                     "\n".join(supplier_lines.split("\n")[2:])]
    supplier_rows = (supplier_rows + [""] * 5)[:5]
    supplier_rows += [f"GSTIN/UIN: {invoice.get('supplier_gstin') or 'Unregistered'}",
                      f"State Name: {invoice.get('state')}, Code: {invoice.get('supplier_state_code')}"]
    for offset, value in enumerate(supplier_rows, start=7):
        _merge(sheet, f"A{start_row+offset}:D{start_row+offset}", value)
    recipient = (
        f"Recipient: Self\n{invoice.get('form_heading')}\n"
        f"GSTIN/UIN: {invoice.get('company_gstin')}"
    )
    _merge(sheet, f"E{start_row+7}:H{start_row+9}", recipient)
    _merge(sheet, f"E{start_row+10}:H{start_row+13}",
           f"Terms of Delivery\n{invoice.get('terms') or '-'}")

    header_row = start_row + 14
    headers = ("Description of Goods/Services", "", "", "HSN/SAC", "Quantity", "Rate", "per", "Amount")
    for column, value in enumerate(headers, start=1):
        sheet.Cells(header_row, column).Value = value
        sheet.Cells(header_row, column).Font.Bold = True
        sheet.Cells(header_row, column).HorizontalAlignment = -4108
    _merge(sheet, f"A{header_row}:C{header_row}", headers[0])

    sheet.Rows(header_row).RowHeight = 34
    sheet.Cells(header_row + 1, 8).Value = "(Rs.)"
    for index, item in enumerate(items):
        row = header_row + 3 + index
        _merge(sheet, f"A{row}:C{row}", item.get("description"))
        sheet.Cells(row, 4).Value = item.get("hsn_sac")
        sheet.Cells(row, 5).Value = item.get("quantity_display") or "-"
        sheet.Cells(row, 6).Value = _number(item.get("rate"))
        sheet.Cells(row, 7).Value = item.get("unit") or "-"
        sheet.Cells(row, 8).Value = _number(item.get("taxable"))

    blank_start = header_row + 3 + len(items)
    blank_end = header_row + 2 + item_rows
    if blank_start <= blank_end:
        _merge(sheet, f"A{blank_start}:C{blank_end}")
        for column in ("D", "E", "F", "G", "H"):
            _merge(sheet, f"{column}{blank_start}:{column}{blank_end}")

    tax_lines = [
        ("Taxable Value", invoice.get("taxable_total")),
        ("CGST", invoice.get("cgst_total")),
        ("SGST", invoice.get("sgst_total")),
        ("IGST", invoice.get("igst_total")),
        ("Compensation Cess", invoice.get("cess_total")),
        ("Round Off", invoice.get("round_off")),
    ]
    current_row = tax_start
    for label, value in tax_lines:
        if Decimal(str(value or 0)) == 0 and label not in {"Taxable Value"}:
            continue
        _merge(sheet, f"A{current_row}:G{current_row}", label)
        sheet.Cells(current_row, 8).Value = _number(value)
        current_row += 1
    total_row = max(start_row + 29, current_row)
    words_row = total_row + 1
    footer_start = words_row + 3
    last_row = footer_start + 5
    _merge(sheet, f"A{total_row}:F{total_row}", "Total")
    _merge(sheet, f"G{total_row}:H{total_row}")
    sheet.Cells(total_row, 7).Value = _number(invoice.get("final_total"))
    sheet.Range(f"A{total_row}:H{total_row}").Font.Bold = True

    _merge(sheet, f"A{words_row}:H{words_row}", "Amount (in words)")
    _merge(sheet, f"A{words_row+1}:H{words_row+2}", invoice.get("amount_words"))
    _merge(sheet, f"A{footer_start}:C{last_row}", "*Amount of Tax is Subject to Reverse Charge")
    _merge(sheet, f"E{footer_start+2}:H{footer_start+2}", f"for {invoice.get('form_heading')}")
    _merge(sheet, f"E{footer_start+3}:H{last_row-1}")
    _merge(sheet, f"F{last_row}:H{last_row}", "Authorised Signatory")
    _insert_image(sheet, signature_path, f"E{footer_start+3}:H{last_row-1}")

    sheet.Cells(footer_start + 1, 8).Value = "E. & O.E"
    whole = sheet.Range(f"A{start_row}:H{last_row}")
    whole.Font.Name = "Aptos"
    whole.Font.Size = 10
    whole.Font.Color = NAVY
    whole.WrapText = True
    whole.VerticalAlignment = -4108
    sheet.DisplayPageBreaks = False
    sheet.Rows(start_row).RowHeight = 28.5
    sheet.Range(f"A{start_row}").Font.Size = 22
    sheet.Range(heading_range).Font.Size = 12
    sheet.Range(f"A{start_row}:H{start_row+1}").Interior.Color = NAVY
    sheet.Range(f"A{start_row}:H{start_row+1}").Font.Color = WHITE
    for address in (f"A{start_row+2}:D{start_row+6}", f"A{start_row+7}:D{start_row+7}",
                    f"E{start_row+7}:H{start_row+9}", f"A{header_row+1}:H{header_row+1}",
                    f"A{words_row}:H{words_row}", f"A{footer_start}:C{last_row}"):
        sheet.Range(address).Interior.Color = PALE_BLUE
    for address in (f"E{start_row+2}:H{start_row+6}", f"E{start_row+10}:H{start_row+13}",
                    f"A{tax_start}:H{total_row-1}", f"A{words_row+1}:H{words_row+2}"):
        sheet.Range(address).Interior.Color = LIGHT_GREY
    for row in range(header_row + 3, blank_end + 1):
        sheet.Rows(row).RowHeight = 27
        if (row - header_row) % 2:
            sheet.Range(f"A{row}:H{row}").Interior.Color = 0xFCFBF9
    for row in (header_row, total_row):
        band = sheet.Range(f"A{row}:H{row}")
        band.Interior.Color = NAVY
        band.Font.Color = WHITE
        band.Font.Bold = True
    sheet.Rows(total_row).RowHeight = 43
    sheet.Range(f"G{total_row}:H{total_row}").Font.Size = 17
    sheet.Range(f"G{total_row}:H{total_row}").NumberFormat = "#,##0.00"
    sheet.Range(f"A{start_row+7}:D{start_row+8}").Font.Bold = True
    sheet.Range(f"A{words_row+1}:H{words_row+2}").Font.Bold = True
    sheet.Rows(words_row).RowHeight = 26
    sheet.Rows(words_row + 1).RowHeight = 31
    sheet.Rows(footer_start + 2).RowHeight = 28
    sheet.Range(f"E{footer_start+2}:H{last_row}").HorizontalAlignment = -4152
    sheet.Range(f"H{footer_start+1}").HorizontalAlignment = -4152
    sheet.Range(f"H{header_row+1}:H{total_row-1}").HorizontalAlignment = -4152
    if items:
        sheet.Range(f"D{header_row+3}:G{header_row+2+len(items)}").HorizontalAlignment = -4108
        sheet.Range(f"F{header_row+3}:F{header_row+2+len(items)}").NumberFormat = "#,##0.00"
    sheet.Range(f"H{header_row+3}:H{total_row-1}").NumberFormat = "#,##0.00"
    for row in (start_row + 3, start_row + 5, start_row + 13, blank_end, words_row + 2, last_row - 1):
        target = sheet.Range(f"A{row}:H{row}") if row not in (start_row + 3, start_row + 5, last_row - 1) else sheet.Range(f"E{row}:H{row}")
        target.Borders(9).LineStyle = 1
        target.Borders(9).Color = 0xE8DACC
    sheet.Application.ActiveWindow.DisplayGridlines = False
    return last_row


def _export_sheet_pdf(sheet, output_path: Path, print_area: str) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.PageSetup.PrintArea = print_area
    with tempfile.TemporaryDirectory(dir=output_path.parent) as temp_dir:
        temp_pdf = Path(temp_dir) / output_path.name
        sheet.ExportAsFixedFormat(0, str(temp_pdf), 0, True, False)
        os.replace(temp_pdf, output_path)
    return output_path


def create_excel_outputs(
    invoices: Sequence[Mapping[str, object]],
    output_path: Path,
    *,
    mode: str,
    pdf_engine: str,
    pdf_paths: Mapping[str, Path],
    logo_path: Path | None,
    signature_path: Path | None,
) -> dict[str, Path]:
    """Create the requested COM workbook and optionally export per-invoice PDFs."""
    excel = start_excel()
    workbook = None
    generated: dict[str, Path] = {}
    try:
        workbook = excel.Workbooks.Add()
        while workbook.Worksheets.Count > 1:
            workbook.Worksheets(workbook.Worksheets.Count).Delete()
        used: set[str] = set()
        if mode != "separate-sheets":
            raise ValueError("Only separate-sheet Excel output is supported.")
        for index, invoice in enumerate(invoices):
            sheet = workbook.Worksheets(1) if index == 0 else workbook.Worksheets.Add(
                After=workbook.Worksheets(workbook.Worksheets.Count)
            )
            sheet.Name = safe_sheet_name(invoice.get("invoice_number"), used)
            last_row = _populate_invoice(
                sheet, invoice, 1, logo_path=logo_path, signature_path=signature_path
            )
            _configure_page(sheet, last_row)
            number = str(invoice.get("invoice_number"))
            generated[number] = _export_sheet_pdf(
                sheet, pdf_paths[number], f"$A$1:$H${last_row}"
            )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        from Application.excel_metadata import save_excel_com
        save_excel_com(workbook, output_path, "invoice", names=(i.get("form_heading") for i in invoices))
        workbook = None
    finally:
        close_workbook(workbook)
        quit_excel(excel)
    return generated


__all__ = [
    "create_excel_outputs",
    "safe_sheet_name",
    "start_excel",
    "close_workbook",
    "quit_excel",
]
