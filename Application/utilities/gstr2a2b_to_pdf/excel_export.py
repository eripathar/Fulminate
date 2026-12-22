"""Microsoft Excel COM rendering for GST portal workbooks."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile


A4_PAPER_SIZE = 9
PORTRAIT = 1
LANDSCAPE = 2
PDF_TYPE = 0
QUALITY_STANDARD = 0
THIN_BORDER_WEIGHT = 2


def export_section_pdf(
    workbook_path: Path,
    section: str,
    output_path: Path,
    *,
    last_row: int,
    last_column: int,
    orientation: str = "portrait",
) -> Path:
    """Render one worksheet to an atomic, print-ready PDF.

    The workbook is opened read-only and closed without saving. All formatting
    changes therefore exist only in Excel's in-memory copy.
    """

    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        raise RuntimeError(
            "GSTR Excel PDF export requires pywin32 and Microsoft Excel on Windows."
        ) from exc

    if last_row < 1 or last_column < 1:
        raise ValueError(f"Worksheet {section!r} has no printable cells.")

    workbook_path = Path(workbook_path).resolve()
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    pythoncom.CoInitialize()
    excel = None
    workbook = None
    sheet = None
    try:
        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.ScreenUpdating = False

        workbook = excel.Workbooks.Open(str(workbook_path), 0, True)
        sheet = workbook.Worksheets.Item(section)
        print_range = sheet.Range(
            sheet.Cells.Item(1, 1),
            sheet.Cells.Item(last_row, last_column),
        )

        print_range.Borders.LineStyle = 1
        print_range.Borders.Weight = THIN_BORDER_WEIGHT

        if section.upper() in {"B2B", "B2B-CDNR", "CDNR"} and last_row > 6:
            for column in range(1, last_column + 1):
                headers = [str(sheet.Cells.Item(row, column).Value or "").strip().lower() for row in (5, 6)]
                if any("trade/legal name" in header for header in headers):
                    cells = sheet.Range(sheet.Cells.Item(7, column), sheet.Cells.Item(last_row, column))
                    cells.WrapText = True
                    for row in range(7, last_row + 1):
                        original_height = sheet.Rows(row).RowHeight
                        sheet.Rows(row).AutoFit()
                        if original_height and sheet.Rows(row).RowHeight < original_height:
                            sheet.Rows(row).RowHeight = original_height
                    continue
                if "irn" in headers:
                    continue
                cells = sheet.Range(sheet.Cells.Item(7, column), sheet.Cells.Item(last_row, column))
                cells.Columns.AutoFit()
                cells.ColumnWidth = max(5, min(cells.ColumnWidth, 18))
            for row in (5, 6):
                sheet.Rows(row).RowHeight = max(sheet.Rows(row).RowHeight or 0, 90)

        setup = sheet.PageSetup
        setup.PrintArea = print_range.Address
        setup.Orientation = PORTRAIT if orientation == "portrait" else LANDSCAPE
        setup.PaperSize = A4_PAPER_SIZE
        setup.Zoom = False
        setup.FitToPagesWide = 1
        setup.FitToPagesTall = False
        setup.LeftMargin = excel.InchesToPoints(0.15)
        setup.RightMargin = excel.InchesToPoints(0.15)
        setup.TopMargin = excel.InchesToPoints(0.20)
        setup.BottomMargin = excel.InchesToPoints(0.22)
        setup.HeaderMargin = excel.InchesToPoints(0.05)
        setup.FooterMargin = excel.InchesToPoints(0.08)
        setup.CenterHorizontally = True
        setup.CenterFooter = "&8Page &P of &N"
        if last_row >= 6:
            setup.PrintTitleRows = "$4:$6"

        with tempfile.TemporaryDirectory(
            prefix="gstr_pdf_", dir=output_path.parent
        ) as temp_dir:
            temp_pdf = Path(temp_dir) / output_path.name
            sheet.ExportAsFixedFormat(
                PDF_TYPE,
                str(temp_pdf),
                QUALITY_STANDARD,
                True,
                False,
            )
            os.replace(temp_pdf, output_path)
        return output_path
    finally:
        if workbook is not None:
            try:
                workbook.Close(False)
            except Exception:
                pass
        if excel is not None:
            try:
                excel.Quit()
            except Exception:
                pass
        sheet = None
        workbook = None
        excel = None
        pythoncom.CoUninitialize()
