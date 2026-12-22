"""Final-projection totals and formatting for the GSTR-2B validation sheet."""
from __future__ import annotations

from collections import defaultdict
from typing import Mapping, Sequence

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import PatternFill

from Application.processing.conso.gstr2b_amendment_trace import append_note

from .gstr2b_rows import _round2


_TAXES = ("IGST", "CGST", "SGST", "Cess")
_AMOUNTS = ("Taxable value", *_TAXES)
_DOC_TYPES = {"B2B", "CDNR", "B2BA", "CDNRA"}
_MATCH_FILL = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
_UNVERIFIED_ORIGINAL = {"Original not found", "Original period not checked"}
UNVERIFIED_AMENDMENT_MOVEMENT = "amendment movement unverified"


def set_amendment_export_fields(
    row: dict, difference: Mapping[str, object], *, amendment_type: str, original_period: str = "",
) -> None:
    row.update(Amendment_Flag="Y", Amendment_Type=amendment_type, Amendment_Ref_Period=original_period)
    for amount in _AMOUNTS:
        row[f"Amendment_Diff_{amount.replace(' value', '')}"] = difference.get(amount, "")


def exclude_unverified_amendment_movements(
    conso_rows: Sequence[dict], amendment_rows: list[dict],
) -> set[str]:
    """Offset unverified B2BA values in validation while preserving source amounts."""
    pending: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for audit in tuple(amendment_rows):
        if audit.get("Values") not in _UNVERIFIED_ORIGINAL or audit.get("type") != "B2BA" or not _eligible(audit):
            continue
        period, supplier = str(audit["Period"]), str(audit["_supplier_gstin"])
        pending[period, supplier].append(audit)
        amendment_rows.append({
            **audit,
            "Values": "Unverified amount excluded from ITC total",
            **{f"Difference {amount.replace(' value', '')}": -_number(audit.get(amount)) for amount in _AMOUNTS},
        })
    for (period, supplier), audits in pending.items():
        _append_summary_note(audits, conso_rows, period, supplier, "Amendment movement unverified and excluded from the ITC total.")
    return {period for period, _supplier in pending}


def _number(value: object) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _eligible(row: Mapping[str, object]) -> bool:
    return str(row.get("ITC Available") or "").strip().upper() == "Y" and str(row.get("RCM") or "").strip().upper() == "N"


def projected_line_totals(
    conso_rows: Sequence[Mapping[str, object]], amendment_rows: Sequence[Mapping[str, object]],
) -> dict[str, dict[str, dict[str, float]]]:
    """Match the workbook's Conso plus Amendments SUMIFS calculation in Python."""
    totals: dict[str, dict[str, dict[str, float]]] = defaultdict(
        lambda: defaultdict(lambda: {tax: 0.0 for tax in _TAXES})
    )
    for row in conso_rows:
        period = str(row.get("Period") or "").strip()
        doc_type = str(row.get("type") or row.get("source") or "").strip().upper()
        if not period or doc_type not in _DOC_TYPES or not _eligible(row):
            continue
        for tax in _TAXES:
            totals[period][doc_type][tax] += _number(row.get(tax))
    for row in amendment_rows:
        period = str(row.get("Period") or "").strip()
        doc_type = str(row.get("type") or "").strip().upper()
        if not period or doc_type not in _DOC_TYPES or not _eligible(row):
            continue
        for tax in _TAXES:
            totals[period][doc_type][tax] += _number(row.get(f"Difference {tax}"))
    return {
        period: {
            doc_type: {tax: _round2(amount) for tax, amount in amounts.items()}
            for doc_type, amounts in by_type.items()
        }
        for period, by_type in totals.items()
    }


def b2ba_supplier_differences(
    conso_rows: Sequence[Mapping[str, object]],
    amendment_rows: Sequence[Mapping[str, object]],
    source_summaries: Mapping[str, Mapping[str, float]] | None,
    *, tolerance: float = 0.01,
) -> dict[str, dict[str, float]]:
    """Compare supplier B2BA summaries with the same adjusted lines used by validation."""
    if source_summaries is None:
        return {}
    detailed: dict[str, dict[str, float]] = defaultdict(lambda: {tax: 0.0 for tax in _TAXES})
    for row in conso_rows:
        if str(row.get("type") or row.get("source") or "").strip().upper() != "B2BA" or not _eligible(row):
            continue
        supplier = str(row.get("Supplier GSTIN") or "").strip().upper()
        if not supplier:
            continue
        for tax in _TAXES:
            detailed[supplier][tax] += _number(row.get(tax))
    for row in amendment_rows:
        if str(row.get("type") or "").strip().upper() != "B2BA" or not _eligible(row):
            continue
        supplier = str(row.get("_supplier_gstin") or "").strip().upper()
        if not supplier:
            continue
        for tax in _TAXES:
            detailed[supplier][tax] += _number(row.get(f"Difference {tax}"))
    differences: dict[str, dict[str, float]] = {}
    for supplier in set(source_summaries) | set(detailed):
        source = source_summaries.get(supplier, {})
        detail = detailed.get(supplier, {})
        delta = {tax: _round2(_number(detail.get(tax)) - _number(source.get(tax))) for tax in _TAXES}
        if any(abs(amount) > tolerance for amount in delta.values()):
            differences[supplier] = delta
    return differences


def tax_amounts_match(
    left: Mapping[str, float], right: Mapping[str, float], *, tolerance: float = 0.01,
) -> bool:
    return all(abs(_round2(_number(left.get(tax)) - _number(right.get(tax)))) <= tolerance for tax in _TAXES)


def _period_key(value: object) -> tuple[int, int]:
    period = str(value or "").strip()
    return (int(period[2:]), int(period[:2])) if len(period) == 6 and period.isdigit() else (0, 0)


def _prior_state_for_group(conso_rows: Sequence[dict], rows: Sequence[dict], period: str, supplier: str) -> dict[str, float]:
    """Return uniquely identified earlier B2B values for a B2BA summary group."""
    references = {
        str(row.get("Original document number") or "").strip().upper(): str(row.get("Original document date") or "").strip()
        for row in rows
        if str(row.get("Original document number") or "").strip()
    }
    supplier_periods = {
        str(row.get("supprd") or "").strip()
        for row in rows
        if str(row.get("supprd") or "").strip()
    }
    prior = {amount: 0.0 for amount in _AMOUNTS}
    if not references:
        return prior
    for row in conso_rows:
        if (
            str(row.get("type") or "").upper() != "B2B"
            or str(row.get("Supplier GSTIN") or "").strip().upper() != supplier
        ):
            continue
        invoice = str(row.get("Invoice number") or "").strip().upper()
        original_date = references.get(invoice)
        if original_date is None:
            continue
        row_date = str(row.get("Invoice Date") or "").strip()
        if original_date and row_date and row_date != original_date:
            continue
        if not (
            _period_key(row.get("Period")) < _period_key(period)
            or any(_period_key(row.get("supprd")) < _period_key(value) for value in supplier_periods)
        ):
            continue
        for amount in _AMOUNTS:
            prior[amount] += _number(row.get(amount))
    return {amount: _round2(value) for amount, value in prior.items()}


def _apply_full_value_summary_support(
    conso_rows: Sequence[dict], amendment_rows: list[dict],
    summaries_by_period: Mapping[str, Mapping[str, Mapping[str, float]] | None], *, tolerance: float,
) -> None:
    """Retain full B2BA value when the supplier summary proves that treatment."""
    for period, summaries in summaries_by_period.items():
        for supplier, summary in (summaries or {}).items():
            b2ba_rows = [
                row for row in conso_rows
                if str(row.get("Period") or "") == period
                and str(row.get("type") or "").upper() == "B2BA"
                and str(row.get("Supplier GSTIN") or "").strip().upper() == supplier
                and _eligible(row)
            ]
            audits = [
                row for row in amendment_rows
                if str(row.get("Period") or "") == period
                and str(row.get("type") or "").upper() == "B2BA"
                and str(row.get("_supplier_gstin") or "").strip().upper() == supplier
                and _eligible(row)
            ]
            if not b2ba_rows or not audits or any(row.get("Values") in _UNVERIFIED_ORIGINAL for row in audits):
                continue
            full_total = {tax: _round2(sum(_number(row.get(tax)) for row in b2ba_rows)) for tax in _TAXES}
            if not tax_amounts_match(full_total, summary, tolerance=tolerance):
                continue
            supported = [row for row in audits if row.get("Values") in {"Amended invoice", "Net amendment"}]
            if not supported:
                continue
            for row in supported:
                for tax in _TAXES:
                    row[f"Difference {tax}"] = 0.0
                if row.get("Values") == "Amended invoice":
                    row["Values"] = "Full value supported by 2B summary"
            supported_invoices = {row.get("Invoice") for row in supported}
            for row in (row for row in b2ba_rows if row.get("Invoice number") in supported_invoices):
                confirmed_taxes = {tax: row[tax] for tax in _TAXES if tax in row} if len(b2ba_rows) == 1 else {}
                set_amendment_export_fields(
                    row, confirmed_taxes, amendment_type="full_value_summary_supported",
                    original_period=str(row.get("Amendment_Ref_Period") or ""),
                )
            invoice_rows = [row for row in supported if row.get("Invoice")]
            _append_summary_note(invoice_rows, conso_rows, period, supplier, "B2BA summary supports the full value.")


def apply_b2ba_summary_support(
    conso_rows: Sequence[dict], amendment_rows: list[dict],
    summaries_by_period: Mapping[str, Mapping[str, Mapping[str, float]] | None],
    *, tolerance: float = 0.01, amendment_mode: str = "final",
) -> None:
    """Describe untraced B2BA rows only when the portal supplier summary supports them."""
    if amendment_mode != "differential":
        _apply_full_value_summary_support(conso_rows, amendment_rows, summaries_by_period, tolerance=tolerance)
    untraced: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in amendment_rows:
        if row.get("Values") not in _UNVERIFIED_ORIGINAL or row.get("type") != "B2BA" or not _eligible(row):
            continue
        key = (str(row.get("Period") or ""), str(row.get("_supplier_gstin") or "").upper())
        if key[0] and key[1]:
            untraced[key].append(row)
    for (period, supplier), rows in untraced.items():
        summaries = summaries_by_period.get(period)
        source = (summaries or {}).get(supplier)
        if source is None:
            _append_summary_note(rows, conso_rows, period, supplier, "Supplier-level B2BA summary is unavailable.")
            continue
        untraced_invoice_keys = {
            str(row.get("Invoice") or "").strip().upper() for row in rows
        }
        matched_conso_rows = [
            row for row in conso_rows
            if (
                str(row.get("Period") or "") == period
                and str(row.get("type") or "").upper() == "B2BA"
                and str(row.get("Supplier GSTIN") or "").strip().upper() == supplier
                and str(row.get("Invoice number") or "").strip().upper() in untraced_invoice_keys
                and _eligible(row)
            )
        ]
        if len(matched_conso_rows) != len(rows):
            _append_summary_note(
                rows, conso_rows, period, supplier,
                "Supplier summary cannot be applied: invoice mapping is ambiguous.",
            )
            continue
        known = {tax: 0.0 for tax in _TAXES}
        for row in conso_rows:
            if str(row.get("Period") or "") != period or str(row.get("type") or "").upper() != "B2BA" or not _eligible(row):
                continue
            if str(row.get("Supplier GSTIN") or "").strip().upper() != supplier:
                continue
            if str(row.get("Invoice number") or "").strip().upper() in untraced_invoice_keys:
                continue
            for tax in _TAXES:
                known[tax] += _number(row.get(tax))
        for row in amendment_rows:
            if (
                row in rows
                or str(row.get("Period") or "") != period
                or str(row.get("type") or "").upper() != "B2BA"
                or str(row.get("_supplier_gstin") or "").strip().upper() != supplier
                or not _eligible(row)
            ):
                continue
            for tax in _TAXES:
                known[tax] += _number(row.get(f"Difference {tax}"))
        residual = {tax: _round2(_number(source.get(tax)) - known[tax]) for tax in _TAXES}
        group_total = {tax: _round2(sum(_number(row.get(tax)) for row in rows)) for tax in _TAXES}
        if tax_amounts_match(residual, group_total, tolerance=tolerance):
            label = "Full value supported by 2B summary" if len(rows) == 1 else "Group value supported by 2B summary"
            for row in rows:
                row["Values"] = label
            if len(rows) == 1:
                row = matched_conso_rows[0]
                confirmed_taxes = {tax: row[tax] for tax in _TAXES if tax in row}
                set_amendment_export_fields(row, confirmed_taxes, amendment_type="first_appearance_summary_supported")
            _append_summary_note(rows, conso_rows, period, supplier, "B2BA summary supports the amendment value.")
        else:
            prior = _prior_state_for_group(conso_rows, matched_conso_rows, period, supplier)
            net_group = {tax: _round2(group_total[tax] - prior[tax]) for tax in _TAXES}
            if any(abs(value) > tolerance for value in prior.values()) and tax_amounts_match(residual, net_group, tolerance=tolerance):
                for row in rows:
                    row["Values"] = "Group value supported by 2B summary"
                note = "B2BA summary supports the group net movement; invoice mapping needs review."
                _append_summary_note(rows, conso_rows, period, supplier, note)
                amendment_rows.append({
                    "Values": "Net amendment", "Period": period, "type": "B2BA", "Original Period": "",
                    "Invoice": "Multiple invoices", "ITC Available": "Y", "RCM": "N", "Notes": note,
                    **{amount: prior[amount] for amount in _AMOUNTS},
                    **{f"Difference {amount.replace(' value', '')}": -prior[amount] for amount in _AMOUNTS},
                    "_supplier_gstin": supplier,
                    "_supplier_period": str(matched_conso_rows[0].get("supprd") or ""),
                })
            elif all(abs(value) <= tolerance for value in residual.values()):
                _append_summary_note(rows, conso_rows, period, supplier, "B2BA summary shows no net change.")
            else:
                _append_summary_note(rows, conso_rows, period, supplier, "B2BA summary partly supports the amendment value.")


def _append_summary_note(rows: Sequence[dict], conso_rows: Sequence[dict], period: str, supplier: str, note: str) -> None:
    invoices = {str(row.get("Invoice") or "").strip().upper() for row in rows}
    for row in rows:
        row["Notes"] = append_note(row.get("Notes"), note)
    for row in conso_rows:
        if (
            str(row.get("Period") or "") == period
            and str(row.get("type") or "").upper() == "B2BA"
            and str(row.get("Supplier GSTIN") or "").strip().upper() == supplier
            and str(row.get("Invoice number") or "").strip().upper() in invoices
        ):
            row["Notes"] = append_note(row.get("Notes"), note)


def apply_validation_match_formatting(sheet, *, hide_cess_column: bool, tolerance: float = 0.01) -> None:
    """Apply green matching only from final Difference formulas, not export-time values."""
    groups = {str(sheet.cell(1, col).value or "").strip(): col for col in range(1, sheet.max_column + 1)}
    difference_start = groups["Difference"]
    heads = ("IGST", "CGST", "SGST") if hide_cess_column else _TAXES
    for row in range(3, sheet.max_row + 1):
        if str(sheet.cell(row, 2).value or "").strip() != "Total":
            continue
        start = row - 4
        for target_row in range(start, row + 1):
            for column in range(1, sheet.max_column + 1):
                cell = sheet.cell(target_row, column)
                if cell.fill.fill_type == "solid" and cell.fill.fgColor.rgb in {"00C6EFCE", "C6EFCE"}:
                    cell.fill = PatternFill()
        if any(UNVERIFIED_AMENDMENT_MOVEMENT in str(sheet.cell(index, 2).value or "") for index in range(start, row)):
            continue
        difference_cells = [sheet.cell(row, difference_start + offset).coordinate for offset, _ in enumerate(heads)]
        checks = [f'ISNUMBER(${cell[0]}${row})' for cell in difference_cells]
        checks.extend(f'ABS(${cell[0]}${row})<={tolerance}' for cell in difference_cells)
        formula = "AND(" + ",".join(checks) + ")"
        sheet.conditional_formatting.add(
            f"A{start}:{sheet.cell(row, sheet.max_column).coordinate}",
            FormulaRule(formula=[formula], fill=_MATCH_FILL),
        )
