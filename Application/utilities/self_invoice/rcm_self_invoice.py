"""Standalone RCM self-invoice validation and output orchestration."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import logging
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Mapping, Sequence

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, Side

if __package__ in {None, ""}:
    project_root = str(Path(__file__).resolve().parents[3])
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

from Application.excel_metadata import save_export

try:
    from .excel_output import create_excel_outputs
    from .pdf_renderer_reportlab import render_invoice_pdf
    from .serial_numbering_check import SerialIssue, check_invoice_sequence
except ImportError:  # Direct execution from this folder.
    from excel_output import create_excel_outputs
    from pdf_renderer_reportlab import render_invoice_pdf
    from serial_numbering_check import SerialIssue, check_invoice_sequence


__version__ = "2.0.0"
LOGGER = logging.getLogger("rcm_self_invoice")
MONEY_STEP = Decimal("0.01")
RUPEE_STEP = Decimal("1")
CONSISTENCY_TOLERANCE = Decimal("0.05")
CHECKPOINT_ROWS = 25
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[A-Z0-9]$")
PAN_PATTERN = re.compile(r"^[A-Z]{3}[PCHFATBLJG][A-Z][0-9]{4}[A-Z]$")

PROCESSING_STATUS_HEADER = "RCM Processing Status"
LEGACY_STATUS_HEADERS = {
    "RCM Validation Status", "RCM Validation Warnings", "RCM Validation Errors",
    "RCM PDF Status", "RCM PDF Path", "RCM PDF Error",
}

INPUT_HEADERS = {
    "supplier_address_line1": "Supplier Address Line 1",
    "supplier_address_line2": "Supplier Address Line 2",
    "supplier_address_line3": "Supplier Address Line 3",
    "company_address_line1": "Company Address Line 1",
    "company_address_line2": "Company Address Line 2",
    "company_address_line3": "Company Address Line 3",
    "cess_rate": "Cess Rate",
    "cess_amount": "Cess Amount",
}

HEADER_ALIASES = {
    "invoice_number": {"invoice number", "invoice no", "invoice no."},
    "invoice_date": {"invoice date", "date", "dated"},
    "supplier_name": {"supplier name", "vendor name"},
    "supplier_gstin": {"supplier gstin", "gstin/uin of supplier"},
    "recipient_gstin": {"gstin/uin of recipient", "recipient gstin", "gstin"},
    "address": {"address", "supplier address"},
    "supplier_address_line1": {
        "supplier address line 1", "supplier address line1", "supplier address 1",
        "address line 1", "address line1",
    },
    "supplier_address_line2": {
        "supplier address line 2", "supplier address line2", "supplier address 2",
        "address line 2", "address line2",
    },
    "supplier_address_line3": {
        "supplier address line 3", "supplier address line3", "supplier address 3",
        "address line 3", "address line3",
    },
    "city": {"city"},
    "state": {"state", "supplier state"},
    "state_code": {"state code", "supplier state code"},
    "pin_code": {"pin code", "pincode", "pin"},
    "country": {"country"},
    "branch": {"branch"},
    "description": {"description of goods/services", "description", "item description"},
    "hsn_sac": {"hsn/sac", "hsn / sac", "hsn", "sac"},
    "quantity": {"quantity", "qty"},
    "unit": {"unit", "per", "uom"},
    "rate": {"rate", "unit rate"},
    "taxable_amount": {"taxable amount", "amount"},
    "gst_rate": {"gst rate", "total gst rate", "tax rate"},
    "cgst_rate": {"cgst rate", "cgst %", "cgst"},
    "sgst_rate": {"sgst rate", "sgst %", "sgst"},
    "igst_rate": {"igst rate", "igst %", "igst"},
    "cess_rate": {"cess rate", "compensation cess rate", "cess %"},
    "cess_amount": {"cess amount", "compensation cess amount", "cess value"},
    "place_of_supply": {"place of supply", "pos"},
    "place_of_supply_code": {"place of supply code", "pos code"},
    "terms": {"terms of delivery", "terms"},
    "form_heading": {"company/form heading", "form heading", "company heading"},
    "company_address": {"company address", "recipient address"},
    "company_address_line1": {
        "company address line 1", "company address line1",
        "recipient address line 1", "recipient address line1",
    },
    "company_address_line2": {
        "company address line 2", "company address line2",
        "recipient address line 2", "recipient address line2",
    },
    "company_address_line3": {
        "company address line 3", "company address line3",
        "recipient address line 3", "recipient address line3",
    },
    "company_state": {"company state", "recipient state"},
    "company_state_code": {"company state code", "recipient state code"},
    "company_gstin": {"company gstin", "recipient company gstin"},
    "authorised_signatory": {"authorised signatory", "authorized signatory"},
    "logo_path": {"logo path"},
    "signature_path": {"signature path", "signatory image path"},
}

STATE_CODES = {
    "jammu and kashmir": "01", "himachal pradesh": "02", "punjab": "03",
    "chandigarh": "04", "uttarakhand": "05", "haryana": "06", "delhi": "07",
    "rajasthan": "08", "uttar pradesh": "09", "bihar": "10", "sikkim": "11",
    "arunachal pradesh": "12", "nagaland": "13", "manipur": "14", "mizoram": "15",
    "tripura": "16", "meghalaya": "17", "assam": "18", "west bengal": "19",
    "jharkhand": "20", "odisha": "21", "chhattisgarh": "22", "madhya pradesh": "23",
    "gujarat": "24", "dadra and nagar haveli and daman and diu": "26",
    "maharashtra": "27", "karnataka": "29", "goa": "30", "lakshadweep": "31",
    "kerala": "32", "tamil nadu": "33", "puducherry": "34",
    "andaman and nicobar islands": "35", "telangana": "36",
    "andhra pradesh": "37", "ladakh": "38", "other territory": "97",
    "centre jurisdiction": "99",
}
VALID_STATE_CODES = frozenset(STATE_CODES.values())


@dataclass
class RowValidation:
    row_number: int
    invoice_number: str
    raw: dict[str, Any]
    values: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors and self.values is not None


@dataclass(frozen=True)
class InvoiceResult:
    row_numbers: tuple[int, ...]
    invoice_number: str
    status: str
    pdf_path: Path | None = None
    error: str = ""

    @property
    def row_number(self) -> int:
        return self.row_numbers[0]


def _normalize_header(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower().replace("_", " "))


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def _clean_path_input(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        return text[1:-1].strip()
    return text


def _optional_decimal(value: Any) -> Decimal | None:
    text = _clean_text(value).replace(",", "").replace("%", "")
    if not text or text.lower() in {"nil", "na", "n/a", "-"}:
        return None
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value: {value}") from exc


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_STEP, rounding=ROUND_HALF_UP)


def _state_code(explicit: Any, state_name: str) -> str:
    raw = _clean_text(explicit)
    if raw:
        code = raw.zfill(2)
        if code in VALID_STATE_CODES:
            return code
        raise ValueError(f"Invalid state code for {state_name or 'the supplied state'}.")
    code = STATE_CODES.get(_normalize_header(state_name))
    if code:
        return code
    raise ValueError(f"State code could not be derived for {state_name}.")


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _clean_text(value)
    patterns = (
        "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%Y",
        "%d.%m.%Y", "%d/%m/%y", "%d %b %Y",
    )
    for pattern in patterns:
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError(
        "Invoice Date must be an Excel date or DD-MM-YYYY, DD/MM/YYYY, YYYY-MM-DD, "
        "DD-MMM-YYYY, DD.MM.YYYY, DD/MM/YY, or DD MMM YYYY."
    )


def _compute_gstin_checksum(body14: str) -> str:
    if len(body14) != 14 or any(char not in GSTIN_CHARS for char in body14):
        raise ValueError("unsupported characters")
    total = 0
    for index, char in enumerate(body14):
        product = GSTIN_CHARS.index(char) * (1 if index % 2 == 0 else 2)
        total += (product // 36) + (product % 36)
    return GSTIN_CHARS[(36 - total % 36) % 36]


def _validate_gstin(value: Any, field_label: str, *, required: bool) -> str:
    gstin = re.sub(r"\s+", "", str(value or "")).upper()
    if not gstin:
        if required:
            raise ValueError(f"{field_label} is required.")
        return ""
    if len(gstin) != 15:
        raise ValueError(f"{field_label} must be exactly 15 characters.")
    if gstin[:2] not in VALID_STATE_CODES:
        raise ValueError(f"{field_label} has an invalid state code.")
    if not PAN_PATTERN.fullmatch(gstin[2:12]) or not GSTIN_PATTERN.fullmatch(gstin):
        raise ValueError(f"{field_label} has an invalid GSTIN structure.")
    if _compute_gstin_checksum(gstin[:14]) != gstin[14]:
        raise ValueError(f"{field_label} has an invalid checksum.")
    return gstin


def _collapse_address(parts: Sequence[str]) -> list[str]:
    clean = [part.strip() for part in parts if part and part.strip()]
    if len(clean) <= 3:
        return clean
    return [clean[0], clean[1], ", ".join(clean[2:])]


def _resolve_address(
    row: Mapping[str, Any],
    *,
    prefix: str,
    legacy_field: str,
    row_number: int,
) -> tuple[list[str], list[str]]:
    explicit = [
        _clean_text(row.get(f"{prefix}_address_line{index}"))
        for index in range(1, 4)
    ]
    if any(explicit):
        return _collapse_address(explicit), []
    combined = str(row.get(legacy_field) or "").strip()
    if not combined:
        return [], []
    if "|" in combined:
        return _collapse_address(combined.split("|")), []
    if "," in combined:
        label = "Supplier" if prefix == "supplier" else "Company"
        warning = (
            f"{label} address split by comma fallback used for row {row_number} - "
            "consider using address-line columns or pipe delimiter."
        )
        return _collapse_address(combined.split(",")), [warning]
    return [combined], []


def _tax_rates(row: Mapping[str, Any], intrastate: bool) -> tuple[Decimal, Decimal, Decimal]:
    total_rate = _optional_decimal(row.get("gst_rate"))
    cgst = _optional_decimal(row.get("cgst_rate"))
    sgst = _optional_decimal(row.get("sgst_rate"))
    igst = _optional_decimal(row.get("igst_rate"))
    for label, value in (("GST Rate", total_rate), ("CGST Rate", cgst),
                         ("SGST Rate", sgst), ("IGST Rate", igst)):
        if value is not None and value < 0:
            raise ValueError(f"{label} cannot be negative.")
    if intrastate:
        if cgst is None and sgst is None and total_rate is not None:
            cgst = sgst = total_rate / 2
        if cgst is None or sgst is None:
            raise ValueError("Intrastate invoice requires CGST Rate and SGST Rate, or a total GST Rate.")
        return cgst, sgst, Decimal("0")
    igst = igst if igst is not None else total_rate
    if igst is None:
        raise ValueError("Interstate invoice requires IGST Rate or a total GST Rate.")
    return Decimal("0"), Decimal("0"), igst


def _validated_invoice_values(
    row: dict[str, Any],
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Validate one source row and calculate its single item and invoice totals."""
    warnings = warnings if warnings is not None else []
    row_number = int(row.get("_row_number") or 0)
    required = {
        "invoice_number": "Invoice Number", "invoice_date": "Invoice Date",
        "supplier_name": "Supplier Name", "state": "State",
        "description": "Description of Goods/Services", "hsn_sac": "HSN/SAC",
        "form_heading": "Company/Form Heading", "company_state": "Company State",
        "company_state_code": "Company State Code",
    }
    missing = [label for field, label in required.items() if not _clean_text(row.get(field))]
    if missing:
        raise ValueError(f"Missing required value(s): {', '.join(missing)}")

    supplier_lines, supplier_warnings = _resolve_address(
        row, prefix="supplier", legacy_field="address", row_number=row_number
    )
    company_lines, company_warnings = _resolve_address(
        row, prefix="company", legacy_field="company_address", row_number=row_number
    )
    warnings.extend(supplier_warnings + company_warnings)
    if not supplier_lines:
        raise ValueError("Supplier address is required.")
    if not company_lines:
        raise ValueError("Company address is required.")

    recipient_gstin = _validate_gstin(
        row.get("company_gstin") or row.get("recipient_gstin"),
        "Company/Recipient GSTIN", required=True,
    )
    supplied_recipient = _clean_text(row.get("recipient_gstin"))
    if supplied_recipient:
        _validate_gstin(supplied_recipient, "GSTIN/UIN of Recipient", required=True)
    supplier_gstin = _validate_gstin(row.get("supplier_gstin"), "Supplier GSTIN", required=False)

    quantity = _optional_decimal(row.get("quantity"))
    rate = _optional_decimal(row.get("rate"))
    taxable = _optional_decimal(row.get("taxable_amount"))
    for label, value in (("Quantity", quantity), ("Rate", rate), ("Taxable Amount", taxable)):
        if value is not None and value < 0:
            raise ValueError(f"{label} cannot be negative.")
    if taxable is None:
        if quantity is None or rate is None:
            raise ValueError("Taxable Amount is required when Quantity and Rate are not both supplied.")
        taxable = _money(quantity * rate)
    elif quantity is not None and rate is not None:
        difference = abs(_money(quantity * rate) - _money(taxable))
        if difference > CONSISTENCY_TOLERANCE:
            warnings.append(
                f"Row {row_number} quantity x rate differs from Taxable Amount by Rs.{difference:.2f}."
            )
    taxable = _money(taxable)

    supplier_state = _clean_text(row.get("state"))
    supplier_state_code = _state_code(row.get("state_code"), supplier_state)
    place_of_supply = _clean_text(row.get("place_of_supply")) or supplier_state
    place_of_supply_code = _state_code(row.get("place_of_supply_code"), place_of_supply)
    company_state_code = _state_code(row.get("company_state_code"), _clean_text(row.get("company_state")))
    if recipient_gstin[:2] != company_state_code:
        raise ValueError("Company State Code does not match the Company/Recipient GSTIN.")
    intrastate = recipient_gstin[:2] == place_of_supply_code
    cgst_rate, sgst_rate, igst_rate = _tax_rates(row, intrastate)
    cgst = _money(taxable * cgst_rate / 100)
    sgst = _money(taxable * sgst_rate / 100)
    igst = _money(taxable * igst_rate / 100)

    cess_rate = _optional_decimal(row.get("cess_rate"))
    cess_amount = _optional_decimal(row.get("cess_amount"))
    if cess_rate is not None and cess_rate < 0:
        raise ValueError("Cess Rate cannot be negative.")
    if cess_amount is not None and cess_amount < 0:
        raise ValueError("Cess Amount cannot be negative.")
    calculated_cess = _money(taxable * (cess_rate or Decimal("0")) / 100)
    if cess_amount is None:
        cess_amount = calculated_cess
    else:
        cess_amount = _money(cess_amount)
        if cess_rate is not None and abs(cess_amount - calculated_cess) > CONSISTENCY_TOLERANCE:
            warnings.append(
                f"Row {row_number} supplied Cess Amount differs from rate calculation by "
                f"Rs.{abs(cess_amount - calculated_cess):.2f}."
            )

    pre_round = _money(taxable + cgst + sgst + igst + cess_amount)
    final_total = pre_round.quantize(RUPEE_STEP, rounding=ROUND_HALF_UP)
    round_off = _money(final_total - pre_round)
    parsed_date = _as_date(row.get("invoice_date"))
    item = {
        "description": _clean_text(row.get("description")),
        "hsn_sac": _clean_text(row.get("hsn_sac")),
        "quantity": quantity,
        "quantity_display": _rate_text(quantity) if quantity is not None else "",
        "rate": rate,
        "rate_display": f"{rate:.2f}" if rate is not None else "",
        "unit": _clean_text(row.get("unit")),
        "taxable": taxable,
        "cgst": cgst, "sgst": sgst, "igst": igst, "cess": cess_amount,
        "cgst_rate": cgst_rate, "sgst_rate": sgst_rate, "igst_rate": igst_rate,
        "cess_rate": cess_rate or Decimal("0"),
        "_row_number": row_number,
    }
    return {
        **row,
        "invoice_date": parsed_date,
        "invoice_date_display": parsed_date.strftime("%d-%m-%Y"),
        "supplier_gstin": supplier_gstin,
        "recipient_gstin": recipient_gstin,
        "company_gstin": recipient_gstin,
        "supplier_address_lines": supplier_lines,
        "company_address_lines": company_lines,
        "supplier_state_code": supplier_state_code,
        "company_state_code": company_state_code,
        "place_of_supply": place_of_supply,
        "place_of_supply_code": place_of_supply_code,
        "intrastate": intrastate,
        "items": [item],
        "quantity": quantity, "rate": rate, "taxable": taxable,
        "cgst_rate": cgst_rate, "sgst_rate": sgst_rate, "igst_rate": igst_rate,
        "cgst": cgst, "sgst": sgst, "igst": igst, "cess": cess_amount,
        "taxable_total": taxable, "cgst_total": cgst, "sgst_total": sgst,
        "igst_total": igst, "cess_total": cess_amount,
        "pre_round_total": pre_round, "round_off": round_off,
        "final_total": final_total, "total": final_total,
        "amount_words": _amount_in_words(final_total),
        "_row_numbers": (row_number,),
    }


def _find_headers(worksheet) -> tuple[int, dict[str, int]]:
    for row_number in range(1, min(worksheet.max_row, 25) + 1):
        normalized = {
            _normalize_header(worksheet.cell(row_number, column).value): column
            for column in range(1, worksheet.max_column + 1)
            if worksheet.cell(row_number, column).value is not None
        }
        columns: dict[str, int] = {}
        for field, aliases in HEADER_ALIASES.items():
            matched = next((normalized[alias] for alias in aliases if alias in normalized), None)
            if matched:
                columns[field] = matched
        if "invoice_number" in columns:
            return row_number, columns
    raise ValueError("Invoice Number column was not found in the first 25 rows.")


def _ensure_columns(worksheet, header_row: int, columns: dict[str, int]) -> dict[str, int]:
    current = {
        _normalize_header(worksheet.cell(header_row, column).value): column
        for column in range(1, worksheet.max_column + 1)
    }
    for field, header in INPUT_HEADERS.items():
        column = current.get(_normalize_header(header))
        if column is None:
            column = worksheet.max_column + 1
            worksheet.cell(header_row, column, header)
        columns[field] = column
        current[_normalize_header(header)] = column
    column = current.get(_normalize_header(PROCESSING_STATUS_HEADER))
    if column is None:
        column = worksheet.max_column + 1
        worksheet.cell(header_row, column, PROCESSING_STATUS_HEADER)
    return {PROCESSING_STATUS_HEADER: column}


def _read_source_rows(worksheet, header_row: int, columns: dict[str, int]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row_number in range(header_row + 1, worksheet.max_row + 1):
        row = {field: worksheet.cell(row_number, column).value for field, column in columns.items()}
        row["_row_number"] = row_number
        row["invoice_number"] = _clean_text(row.get("invoice_number"))
        if any(_clean_text(value) for key, value in row.items() if not key.startswith("_")):
            rows.append(row)
    return rows


def _prevalidate(rows: Sequence[dict[str, Any]]) -> tuple[list[RowValidation], list[SerialIssue]]:
    validations: list[RowValidation] = []
    for row in rows:
        item = RowValidation(int(row["_row_number"]), row["invoice_number"], row)
        try:
            item.values = _validated_invoice_values(row, item.warnings)
        except Exception as exc:
            item.errors.append(_plain_error(exc))
        validations.append(item)
    # Repeated source rows are invoice items and are handled by duplicate grouping;
    # serial analysis should evaluate each invoice number only once.
    unique_invoice_numbers = list(dict.fromkeys(
        item.invoice_number for item in validations if item.invoice_number
    ))
    serial_issues = check_invoice_sequence(unique_invoice_numbers)
    by_number = defaultdict(list)
    for item in validations:
        by_number[item.invoice_number].append(item)
    for issue in serial_issues:
        targets = by_number.get(issue.invoice_number) or validations[:1]
        for target in targets:
            target.warnings.append(f"{issue.issue_type.value}: {issue.message}")
    return validations, serial_issues


def _invoice_identity(values: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        values.get("supplier_gstin") or _normalize_header(values.get("supplier_name")),
        values.get("invoice_date"),
        tuple(values.get("supplier_address_lines", [])),
        values.get("state"), values.get("supplier_state_code"),
        values.get("company_gstin"), values.get("form_heading"),
        tuple(values.get("company_address_lines", [])),
        values.get("company_state"), values.get("company_state_code"),
        values.get("place_of_supply"), values.get("place_of_supply_code"),
        values.get("terms"), values.get("intrastate"),
    )


def _merge_group(group: Sequence[RowValidation]) -> dict[str, Any]:
    base = dict(group[0].values or {})
    if any(_invoice_identity(item.values or {}) != _invoice_identity(base) for item in group[1:]):
        raise ValueError(
            "Repeated invoice number has conflicting invoice-level fields; "
            "correct the source data before merging."
        )
    items = [dict((item.values or {})["items"][0]) for item in group]
    base["items"] = items
    base["_row_numbers"] = tuple(item.row_number for item in group)
    for target, key in (
        ("taxable_total", "taxable"), ("cgst_total", "cgst"), ("sgst_total", "sgst"),
        ("igst_total", "igst"), ("cess_total", "cess"),
    ):
        base[target] = _money(sum((item[key] for item in items), Decimal("0")))
    pre_round = _money(sum(
        (base[key] for key in ("taxable_total", "cgst_total", "sgst_total", "igst_total", "cess_total")),
        Decimal("0"),
    ))
    base["pre_round_total"] = pre_round
    base["final_total"] = pre_round.quantize(RUPEE_STEP, rounding=ROUND_HALF_UP)
    base["total"] = base["final_total"]
    base["round_off"] = _money(base["final_total"] - pre_round)
    base["amount_words"] = _amount_in_words(base["final_total"])
    return base


def _build_invoices(
    validations: Sequence[RowValidation],
    *,
    merge_duplicates: bool,
) -> tuple[list[dict[str, Any]], list[InvoiceResult]]:
    groups: dict[str, list[RowValidation]] = defaultdict(list)
    skipped: list[InvoiceResult] = []
    for item in validations:
        if item.valid:
            groups[item.invoice_number].append(item)
        else:
            skipped.append(InvoiceResult(
                (item.row_number,), item.invoice_number or f"Row {item.row_number}",
                "Skipped - validation error", error="; ".join(item.errors),
            ))
    invoices: list[dict[str, Any]] = []
    for number, group in groups.items():
        if len(group) > 1 and not merge_duplicates:
            skipped.append(InvoiceResult(
                tuple(item.row_number for item in group), number,
                "Skipped - duplicate invoice number",
                error="Repeated invoice rows require multi-item merge confirmation.",
            ))
            continue
        try:
            invoices.append(_merge_group(group))
        except Exception as exc:
            # Conflicting duplicate groups are intentionally not auto-resolved.
            message = _plain_error(exc)
            for item in group:
                item.errors.append(message)
            skipped.append(InvoiceResult(
                tuple(item.row_number for item in group), number,
                "Skipped - duplicate conflict", error=message,
            ))
    return invoices, skipped


def _write_validation(worksheet, columns: Mapping[str, int], item: RowValidation) -> None:
    status = "Validated"
    if item.errors:
        status = "Validation Error:\n" + "\n".join(f"- {message}" for message in item.errors)
    elif item.warnings:
        status = "Validated with Warning:\n" + "\n".join(
            f"- {message}" for message in item.warnings
        )
    worksheet.cell(item.row_number, columns[PROCESSING_STATUS_HEADER], status)


def _write_result(worksheet, columns: Mapping[str, int], result: InvoiceResult) -> None:
    for row_number in result.row_numbers:
        details = result.status
        if result.pdf_path:
            details += f"\nPDF: {result.pdf_path}"
        if result.error:
            details += f"\nDetails: {result.error}"
        worksheet.cell(row_number, columns[PROCESSING_STATUS_HEADER], details)


def _safe_save_workbook(workbook, data_file: Path, *, retries: int = 3) -> Path:
    temp_file = data_file.with_name(f".{data_file.stem}.rcm-status.tmp.xlsx")
    for attempt in range(retries):
        try:
            save_export(workbook, temp_file, 'invoice')
            os.replace(temp_file, data_file)
            return data_file
        except (PermissionError, OSError):
            if attempt + 1 == retries:
                break
            time.sleep(1 + attempt)
        finally:
            if temp_file.exists():
                try:
                    temp_file.unlink()
                except OSError:
                    pass
    recovery = data_file.with_name(
        f"{data_file.stem}_RCM_recovery_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    )
    save_export(workbook, recovery, 'invoice')
    LOGGER.error("Source workbook was locked; statuses saved to recovery workbook %s", recovery.name)
    return recovery


def _safe_filename(invoice_number: str) -> str:
    filename = INVALID_FILENAME_CHARS.sub("_", invoice_number).strip(" .")
    if not filename:
        raise ValueError("Invoice Number cannot be converted to a valid filename.")
    return filename


def _resolve_image_path(
    override: Any,
    rows: Sequence[dict[str, Any]],
    field: str,
    validations: Sequence[RowValidation],
) -> Path | None:
    configured = _clean_path_input(override)
    if not configured:
        configured = next(
            (_clean_path_input(row.get(field)) for row in rows if _clean_path_input(row.get(field))),
            "",
        )
    if not configured:
        return None
    candidate = Path(configured).expanduser()
    if candidate.is_file():
        return candidate.resolve()
    warning = f"{field.replace('_', ' ').title()} file was not found; proceeding without it."
    for item in validations:
        item.warnings.append(warning)
    LOGGER.warning("%s", warning)
    return None


def _rate_text(value: Decimal | None) -> str:
    return format(value.normalize(), "f") if value is not None else ""


def _plain_error(exc: Exception) -> str:
    return str(exc).strip() or exc.__class__.__name__


def _amount_in_words(amount: Decimal) -> str:
    rupees = int(Decimal(amount).quantize(RUPEE_STEP, rounding=ROUND_HALF_UP))
    return f"Indian Rupees {_integer_in_words(rupees)} only"


def _integer_in_words(number: int) -> str:
    if number == 0:
        return "Zero"
    if number < 0 or number > 999_990_000_000:
        raise ValueError("Invoice total is outside the supported amount-in-words range.")
    units = (
        "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
        "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
        "Seventeen", "Eighteen", "Nineteen",
    )
    tens = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")

    def below_thousand(value: int) -> str:
        parts: list[str] = []
        if value >= 100:
            parts.extend((units[value // 100], "Hundred"))
            value %= 100
        if value >= 20:
            parts.append(tens[value // 10])
            value %= 10
        if value:
            parts.append(units[value])
        return " ".join(parts)

    parts: list[str] = []
    crore, remainder = divmod(number, 10_000_000)
    if crore:
        if crore < 1000:
            parts.extend((below_thousand(crore), "Crore"))
        else:
            parts.extend((_integer_in_words(crore), "Crore"))
    for divisor, label in ((100_000, "Lakh"), (1_000, "Thousand")):
        quotient, remainder = divmod(remainder, divisor)
        if quotient:
            parts.extend((below_thousand(quotient), label))
    if remainder:
        parts.append(below_thousand(remainder))
    return " ".join(parts).replace("Indian Rupees ", "").replace(" only", "")


def create_invoice_template(template_path: Path | str) -> Path:
    """Create a neutral A4 invoice template without client-specific branding."""
    path = Path(template_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "invoice format"
    sheet.sheet_view.showGridLines = False
    widths = {"A": 13, "B": 10, "C": 26, "D": 11, "E": 10, "F": 10, "G": 10, "H": 14}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    for row in range(1, 46):
        sheet.row_dimensions[row].height = 15
    merges = (
        "A1:H1", "A2:H2", "A3:A7", "B3:D3", "B4:D7",
        "E3:F4", "G3:H4", "E5:F6", "G5:H6", "E7:F7", "G7:H7",
        "A8:D14", "E8:H10", "E11:H14", "A15:C15",
        "A31:G31", "A32:G32", "A33:G33", "A34:G34", "A35:G35",
        "A36:G36", "A37:G37", "A38:H38", "A39:H41",
        "A42:D46", "E42:H42", "E43:H45", "E46:H46",
    )
    for address in merges:
        sheet.merge_cells(address)
    labels = {
        "A1": "Tax Invoice", "A2": "(Self-generated tax Invoice under RCM)",
        "B3": "Company/Form Heading", "E3": "Invoice No.", "E5": "Dated",
        "E7": "Place of Supply", "A8": "Supplier", "E8": "Recipient: Self",
        "E11": "Terms of Delivery", "A15": "Description of Goods/Services",
        "D15": "HSN/SAC", "E15": "Quantity", "F15": "Rate", "G15": "per",
        "H15": "Amount (Rs.)", "A37": "Total", "A38": "Amount (in words)",
        "A42": "*Amount of Tax is Subject to Reverse Charge",
        "E46": "Authorised Signatory",
    }
    for cell, value in labels.items():
        sheet[cell] = value
    thin = Side(style="thin", color="000000")
    for row in sheet.iter_rows(min_row=1, max_row=46, min_col=1, max_col=8):
        for cell in row:
            cell.font = Font(name="Arial", size=10)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
    sheet["A1"].font = Font(name="Arial", size=14, bold=True)
    sheet["A1"].alignment = Alignment(horizontal="center")
    sheet.page_setup.orientation = "portrait"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_area = "A1:H46"
    save_export(workbook, path, 'invoice_template')
    return path


def _setup_logging(output_dir: Path) -> Path:
    from Application.storage_paths import logs_root
    output_dir = logs_root() / "self-invoice"
    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / f"rcm_run_{datetime.now():%Y%m%d_%H%M%S_%f}.log"
    LOGGER.handlers.clear()
    LOGGER.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    LOGGER.addHandler(file_handler)
    LOGGER.addHandler(console)
    return log_path


def _ask_yes_no(prompt: str, default: bool = True) -> bool:
    suffix = " [Y/n]: " if default else " [y/N]: "
    try:
        answer = input(prompt + suffix).strip().lower()
    except EOFError:
        return default
    if not answer:
        return default
    return answer in {"y", "yes", "1"}


def _choose_output_mode() -> str:
    print("Choose output:")
    print("1. Excel (separate sheets) + PDF")
    print("2. PDFs alone (faster)")
    try:
        choice = input("Enter 1 or 2 [2]: ").strip()
    except EOFError:
        choice = ""
    return "separate-sheets" if choice == "1" else "pdf-only"


def _choose_pdf_output() -> str:
    print("Choose PDF output:")
    print("1. Separate PDF for each invoice")
    print("2. One merged PDF")
    print("3. Both separate and merged PDFs")
    try:
        choice = input("Enter 1, 2, or 3 [1]: ").strip()
    except EOFError:
        choice = ""
    return {"2": "merged", "3": "both"}.get(choice, "separate")


def _merge_pdfs(paths: Sequence[Path], output_path: Path) -> Path:
    from pypdf import PdfWriter

    writer = PdfWriter()
    try:
        for path in paths:
            writer.append(str(path))
        temp_path = output_path.with_name(f".{output_path.stem}.tmp.pdf")
        with temp_path.open("wb") as stream:
            writer.write(stream)
        os.replace(temp_path, output_path)
    finally:
        writer.close()
    return output_path


def generate_rcm_invoices(
    data_path: Path | str,
    template_path: Path | str,
    *,
    output_mode: str = "pdf-only",
    pdf_engine: str = "reportlab",
    pdf_output: str = "separate",
    logo: Path | str | None = None,
    signature: Path | str | None = None,
    merge_duplicates: bool | None = False,
    continue_on_warnings: bool | None = True,
    interactive: bool = False,
) -> list[InvoiceResult]:
    """Prevalidate the workbook, generate outputs, and persist row statuses."""
    data_file = Path(data_path).expanduser().resolve()
    template_file = Path(template_path).expanduser().resolve()
    if not data_file.is_file() or data_file.suffix.lower() != ".xlsx":
        raise ValueError("Select a valid .xlsx data workbook.")
    if not template_file.is_file():
        create_invoice_template(template_file)
    if output_mode not in {"separate-sheets", "pdf-only"}:
        raise ValueError("Invalid output mode.")
    if pdf_output not in {"separate", "merged", "both"}:
        raise ValueError("Invalid PDF output selection.")
    if pdf_engine not in {"reportlab", "com"}:
        raise ValueError("Invalid PDF engine.")
    if output_mode == "separate-sheets":
        pdf_engine = "com"
    try:
        workbook = load_workbook(data_file)
    except PermissionError as exc:
        raise PermissionError(
            f"Cannot read '{data_file.name}'. Close the workbook in Microsoft Excel "
            "and wait for OneDrive to finish syncing, then run the script again."
        ) from exc
    worksheet = workbook.active
    header_row, columns = _find_headers(worksheet)
    status_columns = _ensure_columns(worksheet, header_row, columns)
    rows = _read_source_rows(worksheet, header_row, columns)
    validations, serial_issues = _prevalidate(rows)
    logo_path = _resolve_image_path(logo, rows, "logo_path", validations)
    signature_path = _resolve_image_path(signature, rows, "signature_path", validations)
    for item in validations:
        _write_validation(worksheet, status_columns, item)
    _safe_save_workbook(workbook, data_file)

    warning_count = sum(bool(item.warnings) for item in validations)
    error_count = sum(bool(item.errors) for item in validations)
    duplicate_groups = sum(
        count > 1 for count in Counter(item.invoice_number for item in validations if item.invoice_number).values()
    )
    LOGGER.info(
        "Prevalidation complete: rows=%s valid=%s warnings=%s errors=%s duplicate_groups=%s serial_issues=%s",
        len(validations), len(validations) - error_count, warning_count, error_count,
        duplicate_groups, len(serial_issues),
    )
    valid_count = len(validations) - error_count
    print("\n" + "=" * 62)
    print("RCM PREVALIDATION SUMMARY")
    print("=" * 62)
    print(f"{'Source rows':<32}{len(validations):>8}")
    print(f"{'Valid rows':<32}{valid_count:>8}")
    print(f"{'Rows with warnings':<32}{warning_count:>8}")
    print(f"{'Rows with blocking errors':<32}{error_count:>8}")
    print(f"{'Duplicate invoice groups':<32}{duplicate_groups:>8}")
    print(f"{'Serial-number warnings':<32}{len(serial_issues):>8}")

    problem_rows = [item for item in validations if item.errors or item.warnings]
    if problem_rows:
        print("-" * 62)
        print("ROW / INVOICE ISSUES")
        for item in problem_rows:
            invoice_label = item.invoice_number or "(blank invoice number)"
            print(f"Row {item.row_number} | {invoice_label}")
            for error in item.errors:
                print(f"  ERROR   : {error}")
            for warning in item.warnings:
                print(f"  WARNING : {warning}")
    if serial_issues:
        print("-" * 62)
        print("SERIAL-NUMBER ISSUES")
        for issue in serial_issues:
            print(f"  WARNING : {issue.message}")
    print("=" * 62)

    if valid_count == 0:
        print("No valid invoices are available. Correct the blocking errors and run again.\n")
        results = [
            InvoiceResult(
                (item.row_number,),
                item.invoice_number or f"Row {item.row_number}",
                "Skipped - validation error",
                error="; ".join(item.errors),
            )
            for item in validations
        ]
        for result in results:
            _write_result(worksheet, status_columns, result)
        _safe_save_workbook(workbook, data_file)
        LOGGER.info("Generation stopped: no valid invoices; no output workbook or PDF created.")
        return results
    if continue_on_warnings is None:
        continue_on_warnings = (
            _ask_yes_no("Generate the valid invoices despite these warnings?", True)
            if interactive and warning_count and valid_count else True
        )
    if merge_duplicates is None:
        merge_duplicates = (
            _ask_yes_no("Merge all compatible repeated rows as multi-item invoices?", False)
            if interactive and duplicate_groups else False
        )
    if warning_count and not continue_on_warnings:
        results = [
            InvoiceResult((item.row_number,), item.invoice_number, "Skipped - warnings not accepted",
                          error="Generation stopped because validation warnings were not accepted.")
            for item in validations
        ]
        for result in results:
            _write_result(worksheet, status_columns, result)
        _safe_save_workbook(workbook, data_file)
        return results

    invoices, skipped = _build_invoices(validations, merge_duplicates=merge_duplicates)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    pdf_paths = {
        str(invoice["invoice_number"]): data_file.parent / f"{_safe_filename(str(invoice['invoice_number']))}.pdf"
        for invoice in invoices
    }
    generated: list[InvoiceResult] = []
    try:
        if output_mode == "separate-sheets":
            excel_path = data_file.parent / f"RCM_Invoices_Separate_{timestamp}.xlsx"
            com_pdfs = create_excel_outputs(
                invoices, excel_path, mode=output_mode, pdf_engine="com",
                pdf_paths=pdf_paths, logo_path=logo_path, signature_path=signature_path,
            )
            LOGGER.info("Excel output created: %s", excel_path.name)
            for invoice in invoices:
                number = str(invoice["invoice_number"])
                generated.append(InvoiceResult(
                    tuple(invoice["_row_numbers"]), number, "Generated", com_pdfs[number]
                ))
        elif pdf_engine == "com":
            temporary_excel = data_file.parent / f".RCM_PDF_COM_{timestamp}.xlsx"
            try:
                com_pdfs = create_excel_outputs(
                    invoices, temporary_excel, mode="separate-sheets", pdf_engine="com",
                    pdf_paths=pdf_paths, logo_path=logo_path, signature_path=signature_path,
                )
                for invoice in invoices:
                    number = str(invoice["invoice_number"])
                    generated.append(InvoiceResult(
                        tuple(invoice["_row_numbers"]), number, "Generated", com_pdfs[number]
                    ))
            finally:
                if temporary_excel.exists():
                    temporary_excel.unlink()
        else:
            processed_rows = 0
            next_checkpoint = CHECKPOINT_ROWS
            for invoice in invoices:
                number = str(invoice["invoice_number"])
                try:
                    path = render_invoice_pdf(
                        invoice, pdf_paths[number], logo_path=logo_path, signature_path=signature_path
                    )
                    generated.append(InvoiceResult(tuple(invoice["_row_numbers"]), number, "Generated", path))
                except Exception as exc:
                    generated.append(InvoiceResult(
                        tuple(invoice["_row_numbers"]), number, "Skipped - error", error=_plain_error(exc)
                    ))
                    LOGGER.exception("PDF generation failed for an invoice.")
                    _write_result(worksheet, status_columns, generated[-1])
                    _safe_save_workbook(workbook, data_file)
                    continue
                processed_rows += len(invoice["_row_numbers"])
                if processed_rows >= next_checkpoint:
                    for result in generated:
                        _write_result(worksheet, status_columns, result)
                    _safe_save_workbook(workbook, data_file)
                    while next_checkpoint <= processed_rows:
                        next_checkpoint += CHECKPOINT_ROWS
        if generated and pdf_output in {"merged", "both"}:
            merged_path = data_file.parent / f"RCM_Invoices_Merged_{timestamp}.pdf"
            _merge_pdfs([result.pdf_path for result in generated if result.pdf_path], merged_path)
            LOGGER.info("Merged PDF created: %s", merged_path.name)
        if pdf_output == "merged":
            merged_results = []
            for result in generated:
                if result.pdf_path and result.pdf_path.exists():
                    result.pdf_path.unlink()
                merged_results.append(replace(result, pdf_path=merged_path))
            generated = merged_results
    except Exception:
        LOGGER.exception("Output generation failed.")
        for result in generated:
            _write_result(worksheet, status_columns, result)
        _safe_save_workbook(workbook, data_file)
        raise

    results = skipped + generated
    for result in results:
        _write_result(worksheet, status_columns, result)
    _safe_save_workbook(workbook, data_file)
    LOGGER.info("Generation complete: generated=%s skipped=%s", len(generated), len(skipped))
    return results


def main(argv: Sequence[str] | None = None) -> int:
    script_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Validate and generate RCM self-invoices.")
    parser.add_argument("data_workbook", type=Path)
    parser.add_argument("--template", type=Path, default=script_dir / "Self_invoice_format.xlsx")
    parser.add_argument("--output-mode", choices=("separate-sheets", "pdf-only"))
    parser.add_argument("--pdf-engine", choices=("reportlab", "com"), default="reportlab")
    parser.add_argument("--pdf-output", choices=("separate", "merged", "both"))
    parser.add_argument("--logo")
    parser.add_argument("--signature")
    parser.add_argument("--merge-duplicates", choices=("yes", "no", "ask"), default="ask")
    parser.add_argument("--continue-on-warnings", choices=("yes", "no", "ask"), default="ask")
    parser.add_argument("--non-interactive", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    interactive = not args.non_interactive and sys.stdin is not None and sys.stdin.isatty()
    output_mode = args.output_mode or (_choose_output_mode() if interactive else "pdf-only")
    pdf_output = args.pdf_output or (_choose_pdf_output() if interactive else "separate")
    log_path = _setup_logging(args.data_workbook.expanduser().resolve().parent)
    LOGGER.info(
        "RCM self-invoice version %s started; source=%s template=%s mode=%s engine=%s pdf_output=%s",
        __version__, args.data_workbook.name, args.template.name, output_mode,
        "com" if output_mode == "separate-sheets" else args.pdf_engine, pdf_output,
    )
    merge = None if args.merge_duplicates == "ask" and interactive else args.merge_duplicates == "yes"
    continue_warnings = (
        None if args.continue_on_warnings == "ask" and interactive
        else args.continue_on_warnings != "no"
    )
    try:
        results = generate_rcm_invoices(
            args.data_workbook, args.template, output_mode=output_mode,
            pdf_engine=args.pdf_engine, pdf_output=pdf_output,
            logo=args.logo, signature=args.signature,
            merge_duplicates=merge, continue_on_warnings=continue_warnings,
            interactive=interactive,
        )
    except Exception as exc:
        LOGGER.exception("RCM invoice generation failed: %s", _plain_error(exc))
        print(f"Log: {log_path}")
        return 1
    generated = [result for result in results if result.pdf_path]
    skipped = [result for result in results if not result.pdf_path]
    generated_files = {result.pdf_path for result in generated if result.pdf_path}
    print(
        f"Generated {len(generated_files)} PDF file(s) for {len(generated)} invoice(s). "
        f"Skipped {len(skipped)} invoice(s)."
    )
    if skipped:
        print("Skipped invoices:")
        for result in skipped:
            print(f"- {result.invoice_number}: {result.error or result.status}")
    print(f"Log: {log_path}")
    return 0 if generated or not skipped else 2


if __name__ == "__main__":
    raise SystemExit(main())
