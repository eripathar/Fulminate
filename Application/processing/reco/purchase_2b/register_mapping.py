"""Inspection and temporary canonicalization for Purchase-vs-2B workbooks."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from random import Random
from typing import Any

import pandas as pd
from rapidfuzz.fuzz import partial_ratio

from Application.processing.algo.v2.date_values import parse_reco_date
from Application.processing.algo.v2.prologue import PROLOGUE_SOURCE_ROW_COLUMN
from Application.processing.reco.common.minimal_register import MINIMAL_AMOUNT_COLUMNS
from Application.processing.reco.common.register_import import PURCHASE_REGISTER_IMPORT, normalize_register_amounts
from Application.processing.source_files.xlsx_workbook import open_xlsx, xlsx_sheet_names

PREVIEW_ROW_LIMIT = 15
MAX_EXPLICIT_HEADER_ROW = 10_000
PURCHASE_MAPPING_COLUMNS = (
    "Supplier GSTIN", "Supplier name", "Invoice number", "Invoice Date",
    "Document type", "Taxable value", "IGST", "CGST", "SGST", "Cess",
    "Total Tax", "Invoice Value", "Books S.No.",
)
_CORE_NORMAL = ("Supplier GSTIN", "Invoice number", "Invoice Date", "Taxable value")
_TAX_HEADS = ("IGST", "CGST", "SGST")
_ALIASES = {
    "Supplier GSTIN": ("GSTIN", "GSTIN of Supplier", "Supplier GSTIN/UIN", "Party GSTIN", "Vendor GSTIN", "Gst No",
                       "GSTIN/UIN", "Party GSTIN/UIN", "GSTIN/UIN of Supplier"),
    "Supplier name": ("Supplier Name", "Party Name", "Vendor Name", "Particulars"),
    "Invoice number": ("Invoice No", "Inv No", "Invoice Number", "Invoiceno", "Bill No", "Bill Number", "Document No", "Doc No",
                       "Document Number", "Supplier Invoice No", "Supplier Invoice Number", "Supplier Inv No",
                       "Vendor Invoice No", "Party Invoice No"),
    "Invoice Date": ("Inv Date", "Invoicedt", "Bill Date", "Document Date", "Doc Date", "Doc Dt", "Invoice Dt", "Inv Dt",
                     "Bill Dt", "Supplier Invoice Date", "Supplier Inv Date", "Vendor Invoice Date"),
    "Document type": ("Document Type", "Doc Type", "Invoice Type", "Document Classification", "Invoice Classification", "Type"),
    "Taxable value": ("Taxable Value", "Taxable Amount", "Taxable Amt", "Assessable Value", "Net Taxable Value"),
    "IGST": ("IGST Amount", "IGST Amt", "Integrated Tax Amount"),
    "CGST": ("CGST Amount", "CGST Amt", "Central Tax Amount"),
    "SGST": ("SGST Amount", "SGST Amt", "SGST/UTGST", "SGST/UTGST Amount", "State Tax Amount", "UTGST Amount"),
    "Cess": ("Cess Amount", "Cess Amt"),
    "Total Tax": ("Total GST", "Total Tax Amount", "Total GST Amount"),
    "Invoice Value": ("Invoice Amount", "Invoice Total", "Bill Value", "Bill Amount", "Grand Total", "Gross Total"),
    "Books S.No.": ("Reference", "Books Reference", "S.No", "Sr No", "Serial No", "Voucher No", "Voucher Number", "Vch No"),
}
_TEMPLATE_HINT_MARK = "←"  # the shipped templates start their hint cells with this arrow
_AMBIGUOUS = {
    re.sub(r"[\s_\-/.]+", "", value.casefold())
    for value in (
        "Date", "Name", "Type", "Value", "Amount", "Tax", "Tax Amount", "Total", "Net Amount", "Gross Amount",
        "Reference No", "Ref No", "Voucher Date", "Voucher Type", "Vch Date", "Vch Type", "Posting Date",
        "Voudate", "Voutype", "Vounumbr",
        "Recipient GSTIN", "GSTIN of Recipient", "Company GSTIN", "Buyer GSTIN", "Our GSTIN",
    )
}


_GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9]{3}", re.IGNORECASE)


class PurchaseMappingError(ValueError):
    def __init__(self, message: str, details: dict[str, object]):
        self.details = details
        super().__init__(message)


def validate_purchase_header_row(header_row: int | None) -> int | None:
    if header_row is None:
        return None
    header_row = int(header_row)
    if not 1 <= header_row <= MAX_EXPLICIT_HEADER_ROW:
        raise ValueError(f"Choose a header row from 1 to {MAX_EXPLICIT_HEADER_ROW:,}.")
    return header_row


def inspect_purchase_source(
    path: Path,
    header_row: int | None = None,
    column_mapping: dict[str, int | str] | None = None,
    sheet_name: str | None = None,
    *,
    include_column_samples: bool = False,
    data_start_row: int | None = None,
) -> dict[str, Any]:
    path = Path(path)
    if path.suffix.lower() not in {".xlsx", ".xls", ".csv"}:
        raise ValueError("Purchase mapping supports CSV and Excel files only.")
    header_row = validate_purchase_header_row(header_row)
    selected_sheet, sheet_names = _select_sheet(path, sheet_name)
    rows, scan_end = _read_rows(path, selected_sheet)
    candidates = [
        {"row": index + 1, "cells": [_text(cell) for cell in row]}
        for index, row in enumerate(rows[:scan_end])
    ]
    selected = header_row or _best_header_row(rows[:scan_end])
    preview_start = 1
    if selected > scan_end:
        rows = _read_sample_rows(path, selected_sheet, selected, max_col=None)
        preview_start = scan_end = selected
        if rows:
            candidates.append({"row": selected, "cells": [_text(value) for value in rows[0]]})
    if data_start_row is not None and data_start_row <= selected:
        raise ValueError("The first data row must be after the selected header.")
    offset = selected - preview_start
    headers = list(rows[offset]) if offset < len(rows) else []
    if header_row is not None and not any(_text(value) for value in headers):
        raise ValueError(f"No column headers were found on row {selected}.")
    columns = [{"index": index + 1, "label": _text(label)} for index, label in enumerate(headers)]
    plausible: dict[str, set[int]] = {}
    if column_mapping is None:
        mapping, kinds = _suggest_mapping(headers, plausible=plausible)
    else:
        try:
            mapping, kinds = _validated_mapping(column_mapping, len(headers))
        except ValueError as exc:
            suggested, _ = _suggest_mapping(headers)
            raise PurchaseMappingError(str(exc), {
                "sheet": _GSTIN.sub("[GSTIN]", selected_sheet)[:80],
                "header_row": selected,
                "source_columns": [
                    {"index": column["index"], "label": _GSTIN.sub("[GSTIN]", column["label"])[:80]}
                    for column in columns
                ],
                "required_normal_fields": list(_CORE_NORMAL),
                "normal_tax_options": [["Total Tax"], list(_TAX_HEADS)],
                "accepted_fields": list(PURCHASE_MAPPING_COLUMNS),
                "suggested_mapping": suggested,
            }) from None
    mode, missing = _mode(mapping)
    first_row = data_start_row or selected + 1
    preview = _preview_rows(rows[first_row - preview_start:], mapping)
    used = set(mapping.values())
    conflicts = {field: {"candidates": [columns[index - 1] for index in sorted(indices)],
                         "suggested": mapping.get(field)} for field, indices in plausible.items() if len(indices) > 1}
    header_positions: dict[str, list[int]] = {}
    for column in columns:
        if key := _normal(column["label"]):
            header_positions.setdefault(key, []).append(column["index"])
    header_options = _viable_header_rows(rows[:scan_end]) if header_row is None else []
    worksheet_options = []
    if sheet_name is None and len(sheet_names) > 1:
        with open_xlsx(path) as workbook:
            for sheet in workbook:
                viable = _viable_header_rows(list(sheet.iter_rows(max_row=PREVIEW_ROW_LIMIT, values_only=True)))
                if viable and (sheet.max_row is None or sheet.max_row > viable[0]):
                    worksheet_options.append(sheet.title)
    sheet_review = bool(worksheet_options) and (len(worksheet_options) > 1 or selected_sheet not in worksheet_options)
    result = {
        "sheet_name": selected_sheet, "sheet_names": sheet_names,
        "header_row": selected, "scan_end_row": scan_end, "header_candidates": candidates,
        "source_columns": columns, "column_mapping": mapping, "match_kinds": kinds,
        "unused_source_columns": [column["index"] for column in columns if column["index"] not in used],
        "import_mode": mode, "missing_normal_fields": missing, "preview_rows": preview,
        "mapping_conflicts": conflicts, "competing_header_rows": header_options if len(header_options) > 1 else [],
        "competing_sheets": worksheet_options if sheet_review else [],
        "duplicate_headers": [[columns[index - 1] for index in indices]
                              for indices in header_positions.values() if len(indices) > 1],
        "requires_mapping_review": bool(conflicts or len(header_options) > 1 or sheet_review),
    }
    if include_column_samples:
        result["data_start_row"] = first_row
        if path.suffix.lower() == ".csv":
            with path.open(encoding="utf-8-sig", newline="") as handle:
                result["column_samples"] = _representative_rows(islice(csv.reader(handle), first_row - 1, None), first_row)
        else:
            with open_xlsx(path) as workbook:
                result["column_samples"] = _representative_rows(
                    workbook[selected_sheet].iter_rows(min_row=first_row, max_col=60, values_only=True), first_row,
                )
    return result


def _representative_rows(rows, first_row: int) -> list[dict[str, object]]:
    """Keep three early rows and a bounded, repeatable sample of later rows."""
    early, later = [], []
    population = 0
    random = Random(0)
    for number, row in enumerate(rows, start=first_row):
        row = row[:60]
        if not any(value is not None and value != "" for value in row):
            continue
        if len(early) < 3:
            early.append((number, row))
        else:
            population += 1
            if population <= 12:
                later.append((number, row))
            elif (position := random.randrange(population)) < len(later):
                later[position] = (number, row)
    return [{"row": number, "cells": [_text(value)[:32] for value in row]}
            for number, row in early + sorted(later)]


def load_mapped_purchase_dataframe(
    path: Path,
    *,
    header_row: int,
    column_mapping: dict[str, int | str],
    sheet_name: str | None = None,
    data_start_row: int | None = None,
) -> pd.DataFrame:
    path = Path(path)
    inspected = inspect_purchase_source(path, header_row, column_mapping, sheet_name, data_start_row=data_start_row)
    mapping = inspected["column_mapping"]
    if path.suffix.lower() == ".csv":
        source = pd.read_csv(path, header=header_row - 1, dtype=str, keep_default_na=False,
                             skip_blank_lines=False)
    else:
        with path.open("rb") as workbook_file:
            source = pd.read_excel(
                workbook_file, engine="openpyxl", sheet_name=inspected["sheet_name"],
                header=header_row - 1, dtype=object, keep_default_na=False,
            )
    first_row = data_start_row or header_row + 1
    source = source.iloc[first_row - header_row - 1:]
    result = pd.DataFrame({destination: source.iloc[:, index - 1] for destination, index in mapping.items()})
    result[PROLOGUE_SOURCE_ROW_COLUMN] = range(first_row, first_row + len(result))
    if "Invoice Date" in result:
        result["Invoice Date"] = result["Invoice Date"].map(parse_reco_date)
    source_columns = {destination: str(source.columns[index - 1]) for destination, index in mapping.items()}
    return normalize_register_amounts(result, {}, from_file=True, source_columns=source_columns)


def _read_sample_rows(path: Path, sheet_name: str, first_row: int, *, max_col: int | None = 60) -> list:
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return list(islice(csv.reader(handle), first_row - 1, first_row + 3))
    with open_xlsx(path) as workbook:
        return list(workbook[sheet_name].iter_rows(
            min_row=first_row, max_row=first_row + 3, max_col=max_col, values_only=True,
        ))


def _select_sheet(path: Path, sheet_name: str | None) -> tuple[str, list[str]]:
    if path.suffix.lower() == ".csv":
        if sheet_name:
            raise ValueError("CSV files do not contain worksheets.")
        return "", []
    sheet_names = xlsx_sheet_names(path)
    selected = sheet_name or (
        PURCHASE_REGISTER_IMPORT.sheet_name
        if PURCHASE_REGISTER_IMPORT.sheet_name in sheet_names
        else sheet_names[0]
    )
    if selected not in sheet_names:
        raise ValueError(f"Sheet '{selected}' was not found in {path.name}.")
    return selected, sheet_names


def _read_rows(path: Path, sheet_name: str) -> tuple[list[list[object]], int]:
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return [row for _, row in zip(range(15), csv.reader(handle))], 10
    with open_xlsx(path) as workbook:
        sheet = workbook[sheet_name]
        rows = [
            list(row)
            for row in sheet.iter_rows(
                min_row=1,
                max_row=PREVIEW_ROW_LIMIT,
                values_only=True,
            )
        ]
        return rows, PREVIEW_ROW_LIMIT


def _best_header_row(rows: list[list[object]]) -> int:
    best_row, best_score = 1, -1
    for row_number, row in enumerate(rows, start=1):
        mapping, _ = _suggest_mapping(row)
        if len(mapping) > best_score:
            best_row, best_score = row_number, len(mapping)
    return best_row


def _viable_header_rows(rows: list) -> list[int]:
    return [index for index, row in enumerate(rows, 1) if _mode(_suggest_mapping(row)[0])[0] == "normal"]


def _suggest_mapping(headers: list[object], *, plausible: dict[str, set[int]] | None = None) -> tuple[dict[str, int], dict[str, str]]:
    normalized_headers = [_normal(header) for header in headers]
    exact = {_normal(destination): destination for destination in PURCHASE_MAPPING_COLUMNS}
    aliases = {_normal(alias): destination for destination, names in _ALIASES.items() for alias in names}
    conso = _conso_mapping(normalized_headers)
    recognized_aliases = {name: destination for name, destination in aliases.items()
                          if name not in _AMBIGUOUS and name not in exact}
    contextual = {"name": "Supplier name", "type": "Document type", "vounumbr": "Books S.No."}
    if not {"gstno", "invoiceno", "invoicedt"}.issubset(normalized_headers):
        contextual = {}
    mapping: dict[str, int] = {}
    kinds = dict.fromkeys(PURCHASE_MAPPING_COLUMNS, "unmapped")
    for kind, options in (("exact", exact), ("conso", conso), ("alias", recognized_aliases), ("conso", contextual)):
        for index, name in enumerate(normalized_headers, start=1):
            destination = options.get(name)
            if destination and plausible is not None:
                plausible.setdefault(destination, set()).add(index)
            if destination and destination not in mapping:
                mapping[destination], kinds[destination] = index, kind

    fuzzy_options = aliases | exact
    for index, name in enumerate(normalized_headers, start=1):
        if not name or name in _AMBIGUOUS or name in exact or name in conso or name in recognized_aliases:
            continue
        if _text(headers[index - 1]).startswith(_TEMPLATE_HINT_MARK):
            continue
        if (("gstin" in name and any(role in name for role in ("recipient", "customer", "purchaser", "buyer", "company")))
                or re.search(r"\b(?:rate|percent(?:age)?)\b|%", _text(headers[index - 1]), re.IGNORECASE)
                or (name.startswith(("igst", "cgst", "sgst", "cess")) and name.endswith(("rate", "percent")))):
            continue
        destinations = {destination for candidate, destination in fuzzy_options.items()
                        if partial_ratio(name, candidate) > 80}
        if len(destinations) == 1:
            destination = next(iter(destinations))
            if destination == "Cess" and "cess" not in re.split(r"[\W_]+", _text(headers[index - 1]).casefold()):
                continue
            if plausible is not None:
                plausible.setdefault(destination, set()).add(index)
            if destination not in mapping:
                mapping[destination], kinds[destination] = index, "suggested"
    return mapping, kinds


def _conso_mapping(normalized_headers: list[str]) -> dict[str, str]:
    """Preserve the original Conso layout's precedence over other aliases."""
    sources = {
        "gstno": "Supplier GSTIN", "name": "Supplier name", "invoiceno": "Invoice number",
        "invoicedt": "Invoice Date", "type": "Document type", "igstamount": "IGST",
        "cgstamount": "CGST", "sgstamount": "SGST",
    }
    required = {*sources, "taxablevalue", "cess"}
    return sources if required.issubset(normalized_headers) else {}


def _validated_mapping(raw: dict[str, int | str], column_count: int) -> tuple[dict[str, int], dict[str, str]]:
    if not raw:
        raise ValueError("Map at least one purchase register field.")
    if any(key not in PURCHASE_MAPPING_COLUMNS for key in raw):
        raise ValueError("Use a field name from the accepted fields.")
    mapping: dict[str, int] = {}
    used = set()
    for field, value in raw.items():
        if type(value) is not int and not (isinstance(value, str) and value.strip().isdecimal()):
            raise ValueError(f"{field} must use a whole-number source column from 1 to {column_count}.")
        index = int(value)
        if not 1 <= index <= column_count:
            raise ValueError(f"{field} must use a source column from 1 to {column_count}.")
        if index in used:
            raise ValueError(f"Column {index} is mapped more than once.")
        used.add(index)
        mapping[field] = index
    return mapping, {destination: "unmapped" for destination in PURCHASE_MAPPING_COLUMNS} | {destination: "manual" for destination in mapping}


def _mode(mapping: dict[str, int]) -> tuple[str, list[str]]:
    missing = [column for column in _CORE_NORMAL if column not in mapping]
    if "Total Tax" not in mapping and any(column not in mapping for column in _TAX_HEADS):
        missing.extend(column for column in _TAX_HEADS if column not in mapping)
    if not missing:
        return "normal", []
    return ("minimal" if any(column in mapping for column in MINIMAL_AMOUNT_COLUMNS) else "incomplete"), missing


def _preview_rows(rows: list[list[object]], mapping: dict[str, int]) -> list[dict[str, object]]:
    preview: list[dict[str, object]] = []
    for row in rows:
        values = {destination: _json_value(row[index - 1] if index <= len(row) else None) for destination, index in mapping.items()}
        if any(value not in ("", None) for value in values.values()):
            preview.append(values)
        if len(preview) == 5:
            break
    return preview


def _normal(value: object) -> str:
    return re.sub(r"[\s_\-/.]+", "", _text(value).casefold())


def _text(value: object) -> str:
    return "" if value is None else re.sub(r"\s+", " ", str(value).strip())


def _json_value(value: object) -> object:
    if isinstance(value, (datetime, date)):
        return value.strftime("%d/%m/%Y")
    return _text(value) if value is not None else None
