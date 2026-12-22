from __future__ import annotations
from Application.excel_metadata import save_export

import csv
import shutil
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font

from Application.processing.reco.purchase_2b.prep_purchase import PurchaseRecoWorkbookPayload
from Application.processing.reco.common.register_import import PURCHASE_REGISTER_IMPORT


AUDIT_COLUMNS = (
    "2B Match Status",
    "Matched to 2B Ref.",
    "Aggregation",
    "Reco Note",
)
_EXCEL_MAX_COLUMNS = 16_384
_EXCEL_FORMULA_PREFIXES = ("=", "+", "-", "@")


def seed_books_raw_workbook(payload: PurchaseRecoWorkbookPayload, out_path: Path) -> bool:
    source_path = payload.books_raw_source_path
    if source_path is None or payload.books_raw_audit_by_row is None:
        return False
    source_path = Path(source_path)
    if source_path.suffix.lower() == ".csv":
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "books_raw"
        with source_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.reader(handle):
                worksheet.append(row)
                for cell in worksheet[worksheet.max_row]:
                    cell.data_type = "s"
    else:
        shutil.copy2(source_path, out_path)
        workbook = load_workbook(out_path, data_only=False, keep_links=True)
        source_sheet = payload.books_raw_sheet_name or (
            PURCHASE_REGISTER_IMPORT.sheet_name
            if PURCHASE_REGISTER_IMPORT.sheet_name in workbook.sheetnames
            else workbook.sheetnames[0]
        )
        if source_sheet not in workbook.sheetnames:
            raise ValueError(f"Purchase worksheet '{source_sheet}' is no longer available.")
        worksheet = workbook[source_sheet]
        for other in list(workbook.worksheets):
            if other is not worksheet:
                workbook.remove(other)
        worksheet.title = "books_raw"

    _append_audit_columns(
        worksheet,
        header_row=max(1, int(payload.books_raw_header_row or 1)),
        audit_by_row=payload.books_raw_audit_by_row,
    )
    save_export(workbook, out_path, 'reco')
    workbook.close()
    return True


def _append_audit_columns(worksheet, *, header_row: int, audit_by_row: dict[int, dict[str, str]]) -> None:
    first_column = worksheet.max_column + 1
    if first_column + len(AUDIT_COLUMNS) - 1 > _EXCEL_MAX_COLUMNS:
        raise ValueError("Cannot add books_raw audit columns: the source sheet reaches Excel's column limit.")
    for offset, name in enumerate(AUDIT_COLUMNS):
        cell = worksheet.cell(row=header_row, column=first_column + offset, value=name)
        cell.font = Font(bold=True)
        worksheet.column_dimensions[cell.column_letter].width = 24.0
    for row_number, values in sorted(audit_by_row.items()):
        for offset, name in enumerate(AUDIT_COLUMNS):
            cell = worksheet.cell(
                row=int(row_number),
                column=first_column + offset,
                value=_safe_audit_value(values.get(name, "")),
            )
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def _safe_audit_value(value: object) -> object:
    if isinstance(value, str) and value.startswith(_EXCEL_FORMULA_PREFIXES):
        return f"'{value}"
    return value


__all__ = ["AUDIT_COLUMNS", "seed_books_raw_workbook"]
