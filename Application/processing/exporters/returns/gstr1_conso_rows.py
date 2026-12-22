"""Unified row projection and audit helpers for GSTR-1 consolidation."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zipfile import BadZipFile
from typing import Callable, Iterable, Mapping, Sequence

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from Application.processing.parsers.exceptions import InvalidGSTR1ZipError
from Application.processing.parsers.gstr1zip import flatten_gstr1_payload, _DOC_NATURE_LABELS
from Application.constants import MONTH_ABBR
from Application.processing.ingestion.periods import extract_period_from_name
from Application.processing.source_files.read_files import ArchiveSafetyError
from Application.processing.exporters.returns.conso_first_row_summary import add_first_row_subtotal, add_sum_and_subtotal

MAIN_SHEET = "GSTR1_Conso"
AMENDMENT_SHEET = "Amendment_Audit"
HSN_SHEET = "HSN"
DOCUMENTS_SHEET = "Documents"

MAIN_COLUMNS = [
    "Period", "Section", "Recipient GSTIN", "Document No", "Document Date", "Document Value",
    "Place of Supply", "Reverse Charge", "Invoice Type", "Note Type",
    "Supply Type", "Export Type", "E-Commerce GSTIN", "Rate",
    "Taxable Value", "IGST", "CGST", "SGST", "Cess",
    "Original Document No", "Original Document Date", "Original Period",
    "Original Place of Supply", "UR Type", "Port Code", "Shipping Bill No",
    "Shipping Bill Date", "Nil Rated", "Exempted", "Non-GST",
]
AMENDMENT_COLUMNS = [
    "Values", "Status", "Period", "Section", "Original Section",
    "Recipient GSTIN", "Original Period", "Original Document No",
    "Original Document Date", "Amended Document No", "Amended Document Date",
    "Place of Supply", "Rate", "Taxable Value", "IGST", "CGST", "SGST",
    "Cess", "Notes",
]
HSN_COLUMNS = [
    "Month", "HSN Type", "HSN Code", "UQC",
    "Quantity", "Rate", "Taxable Value", "IGST", "CGST", "SGST", "Cess",
    "Description",
]
DOCUMENT_COLUMNS = [
    "Month", "Document Type", "From Serial", "To Serial", "Issued", "Cancelled", "Net Issued",
]
GSTR1_SHEET_COLUMNS = {
    MAIN_SHEET: MAIN_COLUMNS,
    AMENDMENT_SHEET: AMENDMENT_COLUMNS,
    HSN_SHEET: HSN_COLUMNS,
    DOCUMENTS_SHEET: DOCUMENT_COLUMNS,
}

_AMENDMENT_FAMILY = {
    "B2BA": "B2B", "B2CLA": "B2CL", "B2CSA": "B2CS", "EXPA": "EXP",
    "CDNRA": "CDNR", "CDNURA": "CDNUR", "ATA": "AT", "ATADJA": "ATADJ",
}
_MONEY = ("Taxable Value", "IGST", "CGST", "SGST", "Cess")


def flatten_gstr1_for_conso(payload: dict, period: str) -> dict[str, list[dict]]:
    """Project one portal payload into the four fixed consolidation sheets."""
    output = {sheet: [] for sheet in GSTR1_SHEET_COLUMNS}
    filing_date = _date(payload.get("fil_dt"))
    for row in flatten_gstr1_payload(payload, period=period):
        section = _text(row.get("section")).upper()
        if section == "HSN":
            output[HSN_SHEET].append(_hsn_row(row))
        elif section == "DOC_ISSUE":
            output[DOCUMENTS_SHEET].append(_document_row(row))
        else:
            output[MAIN_SHEET].append(_main_row(row, filing_date))
    return output


def build_amendment_audit(
    rows: Sequence[Mapping[str, object]],
    *,
    load_originals: Callable[[list[str]], Mapping[str, Path]] | None = None,
    selected_periods: Sequence[str] = (),
) -> list[dict]:
    """Build conservative Original/Final/Difference audit rows."""
    originals: dict[tuple, list[Mapping[str, object]]] = defaultdict(list)
    amendment_groups: dict[tuple, list[Mapping[str, object]]] = defaultdict(list)
    for row in rows:
        section = _text(row.get("Section")).upper()
        if section in _AMENDMENT_FAMILY.values():
            originals[_original_identity(row, section)].append(row)
        elif section in _AMENDMENT_FAMILY:
            amendment_groups[_amendment_identity(row, section)].append(row)

    if load_originals is not None:
        external_periods = sorted({
            period for key, amendments in amendment_groups.items()
            if key[0] == "B2CS" and (period := key[1]) not in selected_periods
            and _period_order(period)
            and _period_order(period) < _period_order(_text(amendments[0].get("Period")))
        })
        for period, path in load_originals(external_periods).items() if external_periods else ():
            try:
                from .shared import _load_gstr1_json_from_zip
                original_rows = flatten_gstr1_for_conso(_load_gstr1_json_from_zip(path), period)[MAIN_SHEET]
            except ArchiveSafetyError:
                raise
            except (BadZipFile, InvalidGSTR1ZipError, OSError, ValueError):
                continue
            for row in original_rows:
                if row["Section"] == "B2CS":
                    originals[_original_identity(row, "B2CS")].append(row)

    result: list[dict] = []
    for identity, amended_rows in amendment_groups.items():
        first = amended_rows[0]
        section = _text(first.get("Section")).upper()
        original_section = _AMENDMENT_FAMILY[section]
        candidate_rows = originals.get(_candidate_identity(first, original_section), [])
        ambiguous_chain = sum(1 for key in amendment_groups if key[:-3] == identity[:-3]) > 1
        unverifiable = section == "B2CSA" and (
            len(candidate_rows) != 1 or len(amended_rows) != 1
            or not first.get("Place of Supply") or not first.get("Supply Type")
            or not _period_order(identity[1]) or _period_order(identity[1]) >= _period_order(_text(first.get("Period")))
            or any(not row.get("Summary Amounts Valid") for row in (*candidate_rows, *amended_rows))
        )
        if not candidate_rows or ambiguous_chain or unverifiable:
            note = "Original row not found" if not candidate_rows else (
                "Multiple amendments reference the same original" if ambiguous_chain else "Original or revised amounts could not be verified"
            )
            result.append(_audit_row("WIP", "Unresolved", first, original_section, _amounts(amended_rows), note))
            continue
        original_amounts = _amounts(candidate_rows)
        amended_amounts = _amounts(amended_rows)
        difference = {field: round(amended_amounts[field] - original_amounts[field], 2) for field in _MONEY}
        original_audit = _audit_row("Original", "Matched", first, original_section, original_amounts)
        original_audit["Period"] = candidate_rows[0].get("Period", "")
        result.extend([
            original_audit,
            _audit_row("Final", "Matched", first, original_section, amended_amounts),
            _audit_row("Difference", "Matched", first, original_section, difference),
        ])
    return result


def _period_order(period: str) -> str:
    return period[2:] + period[:2] if len(period) == 6 and extract_period_from_name(period) == period else ""


def display_period(value: object) -> str:
    token = _text(value)
    if len(token) == 6 and token.isdigit() and token[:2] in MONTH_ABBR:
        return f"{MONTH_ABBR[token[:2]]} {token[2:]}"
    return token


def apply_gstr1_workbook_format(workbook, *, include_first_row_subtotals: bool = False, hidden_rows: dict | None = None, hidden_columns: dict | None = None) -> None:
    """Apply compact, auditable formatting to the four conso sheets."""
    for index, sheet_name in enumerate(GSTR1_SHEET_COLUMNS, start=1):
        sheet = workbook[sheet_name]
        if include_first_row_subtotals and sheet_name in (HSN_SHEET, MAIN_SHEET):
            add_sum_and_subtotal(
                sheet, amount_headers=_subtotal_headers(sheet_name), label_column=4, labels=("Sum", "Subtotal"),
            )
            sheet.cell(2, 1, "Count").font = Font(bold=True)
            sheet.cell(2, 2, f'=COUNTA(A4:A{max(4, sheet.max_row)})').font = Font(bold=True)
        elif include_first_row_subtotals:
            add_first_row_subtotal(sheet, amount_headers=_subtotal_headers(sheet_name))
            count = max(0, sheet.max_row - 2)
            if sheet_name == DOCUMENTS_SHEET:
                header_map = {str(cell.value): cell.column for cell in sheet[2]}
                issued = sheet.cell(1, header_map["Issued"]).value or 0
                cancelled = sheet.cell(1, header_map["Cancelled"]).value or 0
                sheet.cell(1, 2, f"{count:,} serial ranges | {issued:,.0f} issued | {cancelled:,.0f} cancelled")
                sheet.merge_cells(start_row=1, start_column=2, end_row=1, end_column=4)
            else:
                sheet.cell(1, 2, f"Records: {count}")
        header_row = (3 if sheet_name in (HSN_SHEET, MAIN_SHEET) else 2) if include_first_row_subtotals else 1
        data_start_row = header_row + 1
        freeze_column = {MAIN_SHEET: "D", HSN_SHEET: "D", DOCUMENTS_SHEET: "C", AMENDMENT_SHEET: "D"}[sheet_name]
        sheet.freeze_panes = f"{freeze_column}{data_start_row}"
        sheet.sheet_view.showGridLines = False
        for cell in sheet[header_row]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if sheet.max_row > header_row:
            table = Table(displayName=f"GSTR1Table{index}", ref=f"A{header_row}:{get_column_letter(sheet.max_column)}{sheet.max_row}")
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showColumnStripes=False)
            sheet.add_table(table)
        else:
            sheet.auto_filter.ref = None
        headers = {str(cell.value): cell.column for cell in sheet[header_row]}
        for field in ("Period", "Month", "Original Period"):
            if field in headers:
                for row in range(data_start_row, sheet.max_row + 1):
                    cell = sheet.cell(row, headers[field])
                    cell.value = display_period(cell.value)
        for index in (hidden_rows or {}).get(sheet_name, []):
            sheet.row_dimensions[data_start_row + index].hidden = True
        _format_columns(sheet, headers, data_start_row=data_start_row)
        for col in range(1, sheet.max_column + 1):
            header = str(sheet.cell(header_row, col).value or "")
            dimension = sheet.column_dimensions[get_column_letter(col)]
            if sheet_name == HSN_SHEET and header == "Description":
                dimension.width = 40
            elif sheet_name == DOCUMENTS_SHEET and header == "Document Type":
                dimension.width = 45
            elif sheet_name == MAIN_SHEET:
                dimension.width = max(14, min(len(header) + 2, 24))
            else:
                old_header = str(sheet.cell(1, col).value or "")
                dimension.width = 36 if old_header in {"Description", "Notes"} else 14
            if sheet_name == MAIN_SHEET and header in {"Nil Rated", "Exempted", "Non-GST"}:
                dimension.hidden = True
            if header in (hidden_columns or {}).get(sheet_name, set()):
                dimension.hidden = True


def _format_columns(sheet, headers: dict[str, int], *, data_start_row: int = 2) -> None:
    text_headers = (
        "Period", "Month", "Original Period", "GSTIN", "Recipient GSTIN", "Document No",
        "Original Document No", "HSN Code", "From Serial", "To Serial",
    )
    date_headers = ("Document Date", "Original Document Date", "Shipping Bill Date", "Filing Date")
    money_headers = (*_MONEY, "Document Value", "Nil Rated", "Exempted", "Non-GST")
    for header in text_headers:
        if header in headers:
            for row in range(data_start_row, sheet.max_row + 1):
                sheet.cell(row, headers[header]).number_format = "@"
    for header in date_headers:
        if header in headers:
            for row in range(data_start_row, sheet.max_row + 1):
                sheet.cell(row, headers[header]).number_format = "dd-mm-yyyy"
    for header in money_headers:
        if header in headers:
            for row in range(data_start_row, sheet.max_row + 1):
                sheet.cell(row, headers[header]).number_format = "#,##0.00"


def _subtotal_headers(sheet_name: str) -> tuple[str, ...]:
    if sheet_name == DOCUMENTS_SHEET:
        return ("Issued", "Cancelled", "Net Issued")
    if sheet_name == HSN_SHEET:
        return ("Quantity", "Taxable Value", "IGST", "CGST", "SGST", "Cess")
    return ("Document Value", "Taxable Value", "IGST", "CGST", "SGST", "Cess")


def _main_row(row: Mapping[str, object], filing_date) -> dict:
    signed = {
        "Taxable Value": _number(row.get("taxable_value")), "IGST": _number(row.get("igst")),
        "CGST": _number(row.get("cgst")), "SGST": _number(row.get("sgst")), "Cess": _number(row.get("cess")),
    }
    document_type = _text(row.get("document_type")).upper()
    recipient = _text(row.get("recipient_gstin"))
    if not recipient:
        recipient = {"SUMMARY": "Summary", "NIL_EXEMPT": "Nil / Exempt"}.get(document_type, "")
    document_value = abs(_number(row.get("document_value")))
    if document_type == "NIL_EXEMPT":
        document_value = signed["Taxable Value"]
    result = {
        "Period": _text(row.get("period")), "Section": _text(row.get("section")).upper(),
        "GSTIN": _text(row.get("gstin")), "Filing Date": filing_date,
        "Recipient GSTIN": recipient, "Document Type": _text(row.get("document_type")),
        "Document No": _text(row.get("document_no")), "Document Date": _date(row.get("document_date")),
        "Document Value": document_value, "Place of Supply": _text(row.get("place_of_supply")),
        "Reverse Charge": _text(row.get("reverse_charge")), "Invoice Type": _text(row.get("invoice_type")),
        "Note Type": _text(row.get("note_type")), "Supply Type": _text(row.get("supply_type")),
        "Export Type": _text(row.get("export_type")), "E-Commerce GSTIN": _text(row.get("ecommerce_gstin")),
        "Rate": _number(row.get("rate")), **signed,
        "Original Document No": _text(row.get("original_invoice_no") or row.get("original_note_no")),
        "Original Document Date": _date(row.get("original_invoice_date") or row.get("original_note_date")),
        "Original Period": _text(row.get("original_period")),
        "Original Place of Supply": _text(row.get("original_place_of_supply")), "UR Type": _text(row.get("ur_type")),
        "Port Code": _text(row.get("port_code")), "Shipping Bill No": _text(row.get("shipping_bill_no")),
        "Shipping Bill Date": _date(row.get("shipping_bill_date")), "Nil Rated": _number(row.get("nil_amount")),
        "Exempted": _number(row.get("exempt_amount")), "Non-GST": _number(row.get("nongst_amount")),
        "Summary Type": _text(row.get("summary_type")), "Summary Amounts Valid": row.get("summary_amounts_valid"),
    }
    return result


def _hsn_row(row: Mapping[str, object]) -> dict:
    return {
        "Month": _text(row.get("period")), "GSTIN": _text(row.get("gstin")), "HSN Type": _text(row.get("hsn_type")),
        "HSN Code": _text(row.get("hsn_code")), "Description": _text(row.get("description")), "UQC": _text(row.get("uqc")),
        "Quantity": _number(row.get("quantity")), "Rate": _number(row.get("rate")),
        "Taxable Value": _number(row.get("taxable_value")), "IGST": _number(row.get("igst")),
        "CGST": _number(row.get("cgst")), "SGST": _number(row.get("sgst")), "Cess": _number(row.get("cess")),
    }


def _document_row(row: Mapping[str, object]) -> dict:
    return {
        "Month": _text(row.get("period")), "GSTIN": _text(row.get("gstin")),
        "Document Type": _document_nature(row.get("doc_nature")), "From Serial": _text(row.get("from_serial")),
        "To Serial": _text(row.get("to_serial")), "Issued": _number(row.get("total_count")),
        "Cancelled": _number(row.get("cancelled_count")), "Net Issued": _number(row.get("net_issued")),
    }


def _document_nature(value: object) -> str:
    token = _text(value)
    try:
        return _DOC_NATURE_LABELS.get(int(token), token)
    except ValueError:
        return token


def _audit_row(values: str, status: str, row: Mapping[str, object], original_section: str, amounts: dict, notes: str = "") -> dict:
    return {
        "Values": values, "Status": status, "Period": row.get("Period", ""), "Section": row.get("Section", ""),
        "Original Section": original_section, "Recipient GSTIN": row.get("Recipient GSTIN", ""),
        "Original Period": row.get("Original Period", ""), "Original Document No": row.get("Original Document No", ""),
        "Original Document Date": row.get("Original Document Date", ""), "Amended Document No": row.get("Document No", ""),
        "Amended Document Date": row.get("Document Date", ""), "Place of Supply": row.get("Place of Supply", ""),
        "Rate": row.get("Rate", 0), **amounts, "Notes": notes,
    }


def _original_identity(row: Mapping[str, object], section: str) -> tuple:
    if section in {"B2CS", "AT", "ATADJ"}:
        key = (section, _text(row.get("Period")), _text(row.get("Place of Supply")), _text(row.get("Supply Type")), _number(row.get("Rate")))
        return (*key, row.get("Summary Type"), row.get("E-Commerce GSTIN")) if section == "B2CS" else key
    return (section, _text(row.get("Recipient GSTIN")), _normal(row.get("Document No")), _date_key(row.get("Document Date")), _number(row.get("Rate")))


def _candidate_identity(row: Mapping[str, object], original_section: str) -> tuple:
    if original_section in {"B2CS", "AT", "ATADJ"}:
        key = (original_section, _text(row.get("Original Period")), _text(row.get("Original Place of Supply") or row.get("Place of Supply")), _text(row.get("Supply Type")), _number(row.get("Rate")))
        return (*key, row.get("Summary Type"), row.get("E-Commerce GSTIN")) if original_section == "B2CS" else key
    return (original_section, _text(row.get("Recipient GSTIN")), _normal(row.get("Original Document No")), _date_key(row.get("Original Document Date")), _number(row.get("Rate")))


def _amendment_identity(row: Mapping[str, object], section: str) -> tuple:
    reference = _text(row.get("Period")) if section == "B2CSA" else _normal(row.get("Document No"))
    return (*_candidate_identity(row, _AMENDMENT_FAMILY[section]), reference, _date_key(row.get("Document Date")), section)


def _amounts(rows: Iterable[Mapping[str, object]]) -> dict[str, float]:
    return {field: round(sum(_number(row.get(field)) for row in rows), 2) for field in _MONEY}


def _text(value: object) -> str:
    return str(value or "").strip()


def _normal(value: object) -> str:
    return "".join(_text(value).upper().split())


def _number(value: object) -> float:
    try:
        return round(float(value or 0.0), 2)
    except (TypeError, ValueError):
        return 0.0


def _date(value: object):
    if isinstance(value, datetime):
        return value
    text = _text(value)
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None if not text else text


def _date_key(value: object) -> str:
    parsed = _date(value)
    return parsed.strftime("%Y%m%d") if isinstance(parsed, datetime) else _normal(parsed)
