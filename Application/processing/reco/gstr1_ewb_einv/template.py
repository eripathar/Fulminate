"""Fallback manual EWB template; untouched portal exports remain preferred."""

from __future__ import annotations
from Application.excel_metadata import excel_writer

from pathlib import Path

import pandas as pd
from openpyxl.worksheet.datavalidation import DataValidation


EWB_TEMPLATE_COLUMNS = (
    "EWB No", "EWB Date", "Supply Type", "Doc.No", "Doc.Date", "Doc.Type",
    "Other Party GSTIN", "From GSTIN", "TO GSTIN", "status", "Main HSN Code",
    "Main HSN Desc", "Assessable Value", "SGST Value", "CGST Value", "IGST Value",
    "CESS Value", "Total Invoice Value", "From GSTIN Info", "TO GSTIN Info",
    "IRN", "Gen.Mode",
)


def generate_ewb_import_template(path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with excel_writer(path, 'register', engine="openpyxl") as writer:
        pd.DataFrame(columns=EWB_TEMPLATE_COLUMNS).to_excel(writer, sheet_name="EWB_Source", index=False)
        ws = writer.book["EWB_Source"]
        headers = {str(cell.value or ""): cell.column for cell in ws[1]}
        for header in ("EWB No", "Doc.No", "Other Party GSTIN", "From GSTIN", "TO GSTIN", "Main HSN Code", "IRN"):
            column = headers[header]
            for row in range(2, 500):
                ws.cell(row, column).number_format = "@"
        _dropdown(ws, headers["Supply Type"], ("Outward Supply", "Outward Export", "Outward Job Work", "Other"))
        _dropdown(ws, headers["Doc.Type"], ("Tax Invoice", "Bill of Supply", "Delivery Challan", "Credit Note", "Debit Note", "Other"))
        _dropdown(ws, headers["status"], ("Active", "Cancelled"))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{ws.cell(1, len(EWB_TEMPLATE_COLUMNS)).coordinate}"
    return path


def _dropdown(ws, column: int, values: tuple[str, ...]) -> None:
    validation = DataValidation(type="list", formula1=f'"{",".join(values)}"', allow_blank=True)
    validation.showErrorMessage = True
    validation.error = "Select a value from the list."
    validation.add(f"{ws.cell(2, column).coordinate}:{ws.cell(499, column).coordinate}")
    ws.add_data_validation(validation)


__all__ = ["EWB_TEMPLATE_COLUMNS", "generate_ewb_import_template"]
