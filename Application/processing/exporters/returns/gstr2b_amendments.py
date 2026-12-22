"""Amendment projection and formula-driven workbook finishing for GSTR-2B Conso."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Sequence

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from Application.processing.conso.gstr2b_amendment_trace import (
    SECTION_16_REVIEW_NOTE,
    append_note,
    is_cross_fy,
    period_from_date,
)
from Application.processing.exporters.common.openpyxl_renderer import preserve_literal_cell
from .gstr2b_rows import _round2
from .gstr2b_validation_projection import set_amendment_export_fields


TAX_FIELDS = ("Taxable value", "IGST", "CGST", "SGST", "Cess")
ORIGINAL_TYPES = {"B2BA": "B2B", "CDNRA": "CDNR"}
MONEY_FIELDS = (*TAX_FIELDS, "Invoice Value")
GREY_FILL = PatternFill("solid", fgColor="D9E1F2")
MEDIUM_SIDE = Side(style="medium", color="000000")
THIN_SIDE = Side(style="thin", color="000000")
_ITEM_LEVEL_SOURCES = {"B2B", "B2BA", "CDNR", "CDNRA"}


@dataclass(frozen=True)
class AmendmentProjection:
    conso_rows: List[dict]
    amendment_rows: List[dict]
    has_amendments: bool
    wip_periods: tuple[str, ...]
    superseded_by: dict[int, int] = field(default_factory=dict)


def normalize_amendment_mode(value: object) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in {"final", "differential", "raw"} else "final"


def _as_text(value: object) -> str:
    return str(value or "").strip()


def _normal_doc(value: object) -> str:
    return "".join(_as_text(value).upper().split())


def _normal_date(value: object) -> str:
    return "".join(ch for ch in _as_text(value) if ch.isdigit())


def _period_key(value: object) -> tuple[int, int]:
    """Sort MMYYYY safely while retaining the exported Period as text."""
    period = _as_text(value)
    if len(period) == 6 and period.isdigit():
        return int(period[2:]), int(period[:2])
    return (0, 0)


def _number(value: object) -> float:
    try:
        return _round2(float(value or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _amounts(row: Mapping[str, object]) -> Dict[str, float]:
    return {field: _number(row.get(field)) for field in TAX_FIELDS}


def _source(row: Mapping[str, object]) -> str:
    return _as_text(row.get("source") or row.get("type")).upper()


def _eligibility(row: Mapping[str, object], source: str) -> tuple[str, str]:
    prefix = "nt" if source in {"CDNR", "CDNRA"} else "inv"
    return (
        _as_text(row.get(f"{prefix}.itcavl") or row.get("itcavl")).upper(),
        _as_text(row.get(f"{prefix}.rev") or row.get("rev")).upper(),
    )


def _original_document(row: Mapping[str, object], source: str) -> tuple[str, str]:
    prefix = "nt" if source == "CDNRA" else "inv"
    original_number = _normal_doc(
        row.get("Original document number") or (row.get(f"{prefix}.ontnum") if prefix == "nt" else row.get(f"{prefix}.oinum"))
    )
    original_date = _normal_date(
        row.get("Original document date")
        or row.get(f"{prefix}.oidt")
        or row.get(f"{prefix}.ontdt")
    )
    return original_number, original_date


def _candidate_key(row: Mapping[str, object], source: str) -> tuple[str, str, str]:
    return (_as_text(row.get("Supplier GSTIN")).upper(), _normal_doc(row.get("Invoice number")), source)


def _export_row(row: Mapping[str, object]) -> dict:
    out = dict(row)
    source = _source(row)
    itc, rcm = _eligibility(row, source)
    out["type"] = source
    out.pop("source", None)
    out["ITC Available"] = itc
    out["RCM"] = rcm
    out.setdefault("Notes", "")
    return out


def _invoice_group_key(row: Mapping[str, object]) -> tuple[str, ...] | None:
    """Identify one physical portal document across item-level source rows."""
    source = _source(row)
    invoice = _normal_doc(row.get("Invoice number"))
    if source not in _ITEM_LEVEL_SOURCES or not invoice:
        return None
    return (
        source,
        _as_text(row.get("Period")),
        _as_text(row.get("Supplier GSTIN")).upper(),
        invoice,
        _normal_date(row.get("Invoice Date")),
        _normal_doc(row.get("Original document number")),
        _normal_date(row.get("Original document date")),
        _as_text(row.get("supprd")),
    )


def _normalise_invoice_rows(rows: Sequence[Mapping[str, object]], *, group_key=_invoice_group_key) -> list[dict]:
    """Collapse legacy rate-wise lines while preserving one row per invoice."""
    normalised: list[dict] = []
    grouped: Dict[tuple[str, ...], dict] = {}
    for raw_row in rows:
        row = _export_row(raw_row)
        key = group_key(row)
        if key is None:
            normalised.append(row)
            continue
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = row
            normalised.append(row)
            continue
        for field in TAX_FIELDS:
            existing[field] = _round2(_number(existing.get(field)) + _number(row.get(field)))
        existing["Invoice Value"] = max(
            _number(existing.get("Invoice Value")), _number(row.get("Invoice Value")),
        )
    return normalised


def _amendment_record(
    *, values: str, period: str, source: str, original_period: str,
    invoice: object, itc: str, rcm: str, tax: Mapping[str, float],
    adjustment: Mapping[str, float | str], notes: str = "", supplier_gstin: object = "", supplier_period: object = "",
) -> dict:
    record = {
        "Values": values, "Period": period, "type": source,
        "Original Period": original_period, "Invoice": invoice or "",
        "ITC Available": itc, "RCM": rcm, "Notes": notes,
    }
    record.update(tax)
    record.update({f"Difference {field.replace(' value', '')}": adjustment[field] for field in TAX_FIELDS})
    record["_supplier_gstin"] = _as_text(supplier_gstin).upper()
    record["_supplier_period"] = _as_text(supplier_period)
    return record


def project_amendments(
    rows: Sequence[Mapping[str, object]], *, amendment_mode: object,
    trace_rows: Sequence[Mapping[str, object]] = (), searched_periods: Sequence[str] = (), monthly_validation: bool = False,
    original_types: Mapping[str, str] = ORIGINAL_TYPES, consolidate_items: bool = True,
) -> AmendmentProjection:
    """Return the single amendment projection used by Conso and Validation."""
    mode = normalize_amendment_mode(amendment_mode)
    conso_rows = _normalise_invoice_rows(rows) if consolidate_items else [_export_row(row) for row in rows]
    superseded_by = {}
    originals: Dict[tuple[str, str, str], List[tuple[int | None, dict]]] = {}
    amendment_groups: Dict[tuple[str, str, str], List[int]] = {}
    searched = {_as_text(period) for period in searched_periods}

    for index, row in enumerate(conso_rows):
        source = _source(row)
        if source in original_types.values():
            originals.setdefault(_candidate_key(row, source), []).append((index, row))
        elif source in original_types:
            family = original_types[source]
            original_number, _ = _original_document(row, source)
            group_document = original_number or _normal_doc(row.get("Invoice number"))
            group_key = (_as_text(row.get("Supplier GSTIN")).upper(), group_document, family)
            amendment_groups.setdefault(group_key, []).append(index)
    for row in map(_export_row, trace_rows):
        if (source := _source(row)) in original_types.values():
            originals.setdefault(_candidate_key(row, source), []).append((None, row))

    output: List[dict] = []
    wip_periods: set[str] = set()
    for group_key, amendment_indexes in amendment_groups.items():
        for index in amendment_indexes:
            row = conso_rows[index]
            source = _source(row)
            period = _as_text(row.get("Period"))
            itc, rcm = _eligibility(row, source)
            current = _amounts(row)
            original_number, original_date = _original_document(row, source)
            monthly = monthly_validation and source == "B2BA"
            if monthly:
                set_amendment_export_fields(row, {}, amendment_type="unverified")
            target_period = period_from_date(original_date)
            cross_fy_note = SECTION_16_REVIEW_NOTE if is_cross_fy(period, target_period) else ""
            candidates = [
                (position, candidate)
                for position, candidate in (originals.get(group_key, ()) if original_number else ())
                if (_period_key(candidate.get("Period")) < _period_key(period)
                    or (monthly and position is not None and candidate.get("Period") == period))
                and (not original_date or _normal_date(candidate.get("Invoice Date")) == original_date)
            ]
            checked_without_original = bool(target_period) and target_period in searched and not candidates
            untraced_original = bool(target_period) and target_period not in searched and not candidates
            missing_reference_period = monthly and not candidates and not target_period
            is_wip = len(amendment_indexes) > 1 or (
                bool(original_number) and len(candidates) != 1
                and not (checked_without_original or untraced_original or missing_reference_period)
            )
            if is_wip:
                notes = append_note("Review required: multiple amendment records.", cross_fy_note)
                row["Notes"] = notes
                output.append(_amendment_record(
                    values="Review required", period=period, source=source, original_period="",
                    invoice=row.get("Invoice number"), itc=itc, rcm=rcm, tax=current,
                    adjustment={field: 0.0 for field in TAX_FIELDS}, notes=notes, supplier_gstin=row.get("Supplier GSTIN"), supplier_period=row.get("supprd"),
                ))
                wip_periods.add(period)
                continue

            if checked_without_original or untraced_original or missing_reference_period:
                notes = "Original invoice not found in the checked return." if checked_without_original else "Original period was not verified."
                if untraced_original:
                    notes = "Original period was not included for review."
                notes = append_note(notes, cross_fy_note)
                row["Notes"] = notes
                output.append(_amendment_record(
                    values="Original not found" if checked_without_original else "Original period not checked",
                    period=period, source=source, original_period=target_period,
                    invoice=row.get("Invoice number"), itc=itc, rcm=rcm, tax=current,
                    adjustment={field: "" if monthly else 0.0 for field in TAX_FIELDS}, notes=notes, supplier_gstin=row.get("Supplier GSTIN"), supplier_period=row.get("supprd"),
                ))
                continue

            original_index, original = candidates[0] if candidates else (None, None)
            original_values = _amounts(original or {})
            delta = {field: _round2(current[field] - original_values[field]) for field in TAX_FIELDS}
            original_period = _as_text((original or {}).get("Period"))
            same_period = monthly and original is not None and original_period == period
            row["Notes"] = append_note(row.get("Notes"), cross_fy_note)
            if monthly:
                set_amendment_export_fields(row, current if same_period else delta, amendment_type="existing_original", original_period=original_period)

            if original is not None:
                original_itc, original_rcm = _eligibility(original, original_types[source])
                adjustment_factor = int(mode == "final") - int(same_period)
                og_adjustment = {field: original_values[field] * adjustment_factor for field in TAX_FIELDS}
                output.append(_amendment_record(
                    values="Original invoice", period=original_period, source=original_types[source],
                    original_period=original_period, invoice=original.get("Invoice number"),
                    itc=original_itc, rcm=original_rcm, tax=original_values, adjustment=og_adjustment,
                    notes=cross_fy_note, supplier_gstin=original.get("Supplier GSTIN"), supplier_period=original.get("supprd"),
                ))
                if mode == "final" and original_index is not None:
                    superseded_by[original_index] = index
                    for field in MONEY_FIELDS:
                        conso_rows[original_index][field] = 0.0
                    conso_rows[original_index]["Notes"] = "Original invoice replaced by a later amendment."

            if mode == "differential" and not same_period:
                row.update(delta)
            use_audit_delta = mode in {"final", "raw"} and not same_period
            final_adjustment = {field: -current[field] if use_audit_delta else 0.0 for field in TAX_FIELDS}
            difference_adjustment = delta if use_audit_delta else dict.fromkeys(TAX_FIELDS, 0.0)
            output.append(_amendment_record(
                values="Same-period revision" if same_period else "Amended invoice", period=period, source=source, original_period=original_period,
                invoice=row.get("Invoice number"), itc=itc, rcm=rcm, tax=current,
                adjustment=final_adjustment, notes=cross_fy_note, supplier_gstin=row.get("Supplier GSTIN"), supplier_period=row.get("supprd"),
            ))
            output.append(_amendment_record(
                values="Same-period ITC movement" if same_period else "Net amendment", period=period, source=source, original_period=original_period,
                invoice=row.get("Invoice number"), itc=itc, rcm=rcm, tax=current if same_period else delta, adjustment=difference_adjustment,
                supplier_gstin=row.get("Supplier GSTIN"), supplier_period=row.get("supprd"),
            ))

    return AmendmentProjection(conso_rows=conso_rows, amendment_rows=output, has_amendments=bool(amendment_groups), wip_periods=tuple(sorted(wip_periods)), superseded_by=superseded_by)


def _add_table(sheet, name: str, *, header_row: int = 1) -> None:
    if sheet.max_row <= header_row:
        return
    table = Table(displayName=name, ref=f"A{header_row}:{get_column_letter(sheet.max_column)}{sheet.max_row}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium4", showRowStripes=True, showColumnStripes=False)
    sheet.add_table(table)


def add_amendments_sheet(
    workbook, rows: Sequence[Mapping[str, object]], *, as_table: bool = True, amount_format: str = "0.00",
) -> None:
    if not rows:
        return
    sheet = workbook.create_sheet("Amendments")
    headers = [
        "Values", "Period", "type", "Original Period", "Invoice", "ITC Available", "RCM",
        *TAX_FIELDS, "Difference Taxable", "Difference IGST", "Difference CGST", "Difference SGST", "Difference Cess", "Notes",
    ]
    frame = pd.DataFrame(rows).reindex(columns=headers)
    for values in [headers, *frame.itertuples(index=False, name=None)]:
        sheet.append(list(values))
    if as_table:
        _add_table(sheet, "Amendments")
    else:
        sheet.auto_filter.ref = f"A1:{get_column_letter(sheet.max_column)}{sheet.max_row}"
    sheet.freeze_panes = "A2"
    for col in range(1, sheet.max_column + 1):
        sheet.column_dimensions[get_column_letter(col)].width = 18
        sheet.cell(1, col).alignment = Alignment(horizontal="center")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            preserve_literal_cell(cell)
        for cell in row[7:17]:
            cell.number_format = amount_format
        if row[0].value == "Difference":
            for cell in row:
                cell.font = Font(bold=True, italic=True)


def apply_conso_table_format(sheet, *, header_row: int = 1) -> None:
    _add_table(sheet, "Conso", header_row=header_row)
    data_start_row = header_row + 1
    sheet.freeze_panes = f"A{data_start_row}"
    headers = {str(sheet.cell(header_row, col).value): col for col in range(1, sheet.max_column + 1)}
    for name in ("Period", "type", "Supplier GSTIN", "Invoice number", "Original document number", "Document type", "ITC Available", "RCM"):
        if name in headers:
            for row in range(data_start_row, sheet.max_row + 1):
                sheet.cell(row, headers[name]).number_format = "@"
    notes_col = headers.get("Notes")
    if notes_col:
        for row in range(data_start_row, sheet.max_row + 1):
            if str(sheet.cell(row, notes_col).value or "").startswith("Original invoice replaced by"):
                for cell in sheet[row]:
                    cell.fill = GREY_FILL


def _sumifs(table: str, amount: str, period: str, doc_type: str) -> str:
    return (
        f'=SUMIFS({table}[{amount}],\n{table}[Period],"{period}",\n'
        f'{table}[type],"{doc_type}",\n{table}[ITC Available],"Y",\n{table}[RCM],"N")'
    )


def apply_validation_formulas(
    sheet,
    *,
    has_amendments: bool,
    hide_cess_column: bool,
    write_detail_formulas: bool = True,
) -> None:
    groups = {str(sheet.cell(1, col).value or "").strip(): col for col in range(1, sheet.max_column + 1)}
    detailed_start = groups["GSTR 2B - Detailed"]
    sysgen_start = groups["Sysgen GSTR 3B - 4A5"]
    difference_start = groups["Difference"]
    tax_heads = ("IGST", "CGST", "SGST") if hide_cess_column else ("IGST", "CGST", "SGST", "Cess")
    last_period = ""
    for row in range(3, sheet.max_row + 1):
        if sheet.cell(row, 1).value:
            last_period = str(sheet.cell(row, 1).value)
        label = str(sheet.cell(row, 2).value or "")
        doc_type = label.split(" ")[0]
        if doc_type == "Total":
            if write_detail_formulas:
                for offset, _tax in enumerate(tax_heads):
                    detail = sheet.cell(row, detailed_start + offset)
                    detail.value = f"=ROUND(SUM({detail.column_letter}{row - 4}:{detail.column_letter}{row - 1}),2)"
                    difference = sheet.cell(row, difference_start + offset)
                    if label == "Total":
                        difference.value = f"=ROUND({detail.column_letter}{row}-{sheet.cell(row, sysgen_start + offset).column_letter}{row},2)"
            continue
        if doc_type not in {"B2B", "CDNR", "B2BA", "CDNRA"}:
            continue
        if write_detail_formulas:
            for offset, tax in enumerate(tax_heads):
                formula = _sumifs("Conso", tax, last_period, doc_type)
                if has_amendments:
                    formula += "\n+" + _sumifs("Amendments", f"Difference {tax}", last_period, doc_type)[1:]
                cell = sheet.cell(row, detailed_start + offset, f"=ROUND({formula[1:]},2)")
                cell.alignment = Alignment(wrap_text=True)
                cell.number_format = "0.00"
    for row in range(3, sheet.max_row + 1):
        if str(sheet.cell(row, 2).value or "") == "Total":
            for col in range(1, sheet.max_column + 1):
                cell = sheet.cell(row, col)
                cell.font = Font(bold=True)
                cell.border = Border(top=MEDIUM_SIDE, bottom=MEDIUM_SIDE)
        else:
            for col in (1, detailed_start, sysgen_start, difference_start):
                sheet.cell(row, col).border = Border(left=THIN_SIDE)
    sheet.freeze_panes = "A3"
    sheet.sheet_view.showGridLines = False
