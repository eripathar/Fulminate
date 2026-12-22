"""Narrow portal B2BA controls; separate from final ITC eligibility."""
from __future__ import annotations

from collections import defaultdict
from typing import Mapping, Sequence

from .gstr2b_rows import _round2


_AMOUNTS = ("Taxable value", "IGST", "CGST", "SGST", "Cess")
_TAXES = _AMOUNTS[1:]


def _number(value: object) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _text(value: object) -> str:
    return str(value or "").strip()


def _group_key(row: Mapping[str, object]) -> tuple[str, str]:
    return (_text(row.get("Supplier GSTIN") or row.get("_supplier_gstin")).upper(), _text(row.get("supprd") or row.get("_supplier_period")))


def extract_b2ba_summary_groups(payload: Mapping[str, object]) -> dict[tuple[str, str], dict[str, float]] | None:
    """Read cpsumm.b2ba by supplier and supplier period; None means unavailable."""
    data = payload.get("data", {})
    cpsumm = data.get("cpsumm") if isinstance(data, Mapping) else None
    items = cpsumm.get("b2ba") if isinstance(cpsumm, Mapping) else None
    if not isinstance(items, list):
        return None
    groups: dict[tuple[str, str], dict[str, float]] = {}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        key = (_text(item.get("ctin")).upper(), _text(item.get("supprd")))
        if not all(key):
            continue
        group = groups.setdefault(key, {"ttldocs": 0.0, **{amount: 0.0 for amount in _AMOUNTS}})
        group["ttldocs"] += _number(item.get("ttldocs"))
        for amount, source in zip(_AMOUNTS, ("txval", "igst", "cgst", "sgst", "cess")):
            group[amount] += _number(item.get(source))
    return {key: {name: _round2(value) for name, value in values.items()} for key, values in groups.items()}


def apply_zero_summary_adapter(
    conso_rows: Sequence[dict], amendment_rows: list[dict],
    summaries_by_period: Mapping[str, dict[tuple[str, str], dict[str, float]] | None], *, tolerance: float = 0.01,
) -> set[str]:
    """Add an explicit effective-zero adjustment for the tightly evidenced portal anomaly."""
    applied_periods: set[str] = set()
    untraced: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for audit in amendment_rows:
        if _text(audit.get("Values")) != "Original not found" or _text(audit.get("type")).upper() != "B2BA":
            continue
        supplier, supplier_period = _group_key(audit)
        period = _text(audit.get("Period"))
        if period and supplier and supplier_period:
            untraced[(period, supplier, supplier_period)].append(audit)
    for (period, supplier, supplier_period), audits in untraced.items():
        summary = (summaries_by_period.get(period) or {}).get((supplier, supplier_period))
        if summary is None or len(audits) != 1 or _number(summary.get("ttldocs")) != 1:
            continue
        if any(abs(_number(summary.get(amount))) > tolerance for amount in _AMOUNTS):
            continue
        invoice = _text(audits[0].get("Invoice")).upper()
        detail = [
            row for row in conso_rows
            if _text(row.get("Period")) == period
            and _text(row.get("type") or row.get("source")).upper() == "B2BA"
            and _group_key(row) == (supplier, supplier_period)
        ]
        matched = [row for row in detail if _text(row.get("Invoice number")).upper() == invoice]
        if len(detail) != 1 or len(matched) != 1:
            continue
        row = matched[0]
        if _text(row.get("ITC Available") or row.get("itcavl")).upper() != "Y" or _text(row.get("RCM") or row.get("rev")).upper() != "N":
            continue
        note = "B2BA summary confirms no net change."
        row["Notes"] = f"{row.get('Notes')}; {note}" if row.get("Notes") else note
        audits[0]["Values"] = "Zero net effect supported by 2B summary"
        audits[0]["Notes"] = f"{audits[0].get('Notes')}; {note}" if audits[0].get("Notes") else note
        adjustment = {
            amount: _round2(-_number(row.get(amount))) for amount in _AMOUNTS
        }
        amendment_rows.append({
            "Values": "Zero net effect supported by 2B summary", "Period": period, "type": "B2BA", "Original Period": audits[0].get("Original Period") or "",
            "Invoice": row.get("Invoice number") or "", "ITC Available": "Y", "RCM": "N", "Notes": note,
            **{amount: _number(row.get(amount)) for amount in _AMOUNTS},
            **{f"Difference {amount.replace(' value', '')}": adjustment[amount] for amount in _AMOUNTS},
            "_supplier_gstin": supplier, "_supplier_period": supplier_period,
        })
        applied_periods.add(period)
    return applied_periods


def b2ba_structural_status(
    conso_rows: Sequence[Mapping[str, object]], amendment_rows: Sequence[Mapping[str, object]],
    summaries: dict[tuple[str, str], dict[str, float]] | None, *,
    period_summary: Mapping[str, float] | None = None, tolerance: float = 0.01,
) -> str:
    """Return one conservative status for the period's unfiltered portal control."""
    has_b2ba = any(
        _text(row.get("type") or row.get("source")).upper() == "B2BA"
        for row in (*conso_rows, *amendment_rows)
    )
    if summaries is None:
        if not has_b2ba:
            return "No B2BA movement"
        if period_summary is None:
            return "Supplier-level summary unavailable"
        period_movement = {tax: 0.0 for tax in _TAXES}
        for row in conso_rows:
            if _text(row.get("type") or row.get("source")).upper() != "B2BA":
                continue
            for tax in _TAXES:
                period_movement[tax] += _number(row.get(tax))
        for row in amendment_rows:
            if _text(row.get("type") or row.get("source")).upper() != "B2BA":
                continue
            for tax in _TAXES:
                period_movement[tax] += _number(row.get(f"Difference {tax}"))
        if all(abs(_round2(period_movement[tax] - _number(period_summary.get(tax)))) <= tolerance for tax in _TAXES):
            return "B2BA total validated; supplier-level summary unavailable"
        return "B2BA detail does not match portal summary"
    movements: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: {amount: 0.0 for amount in _AMOUNTS})
    counts: dict[tuple[str, str], int] = defaultdict(int)
    untraced = False
    for row in conso_rows:
        if _text(row.get("type") or row.get("source")).upper() != "B2BA":
            continue
        key = _group_key(row)
        if not all(key):
            return "Supplier filing period unavailable"
        counts[key] += 1
        for amount in _AMOUNTS:
            movements[key][amount] += _number(row.get(amount))
    for row in amendment_rows:
        if _text(row.get("type")).upper() != "B2BA":
            continue
        if _text(row.get("Values")) in {"Original not found", "Original period not checked", "Review required"}:
            untraced = True
        key = _group_key(row)
        if not all(key):
            continue
        for amount in _AMOUNTS:
            movements[key][amount] += _number(row.get(f"Difference {amount.replace(' value', '')}"))
    mismatch = False
    for key in set(movements) | set(summaries):
        summary = summaries.get(key)
        if summary is None or counts.get(key, 0) != int(_number(summary.get("ttldocs"))):
            mismatch = True
            continue
        if any(abs(_round2(movements[key][amount] - _number(summary.get(amount)))) > tolerance for amount in _AMOUNTS):
            mismatch = True
    if mismatch:
        return "Original invoice not found - review required" if untraced else "B2BA detail does not match portal summary"
    return "OK - exclusions explained"
