"""Preflight rules for tracing GSTR-2B amendment originals."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Mapping, Sequence

from Application.processing.ingestion.periods import period_to_fy


AMENDMENT_TYPES = {"B2BA", "CDNRA"}
SECTION_16_REVIEW_NOTE = (
    "Cross-FY amendment — Section 16(4) review required. Verify whether "
    "Section 16(5) or 16(6) relief applies."
)


def _text(value: object) -> str:
    return str(value or "").strip()


def source_of(row: Mapping[str, object]) -> str:
    return _text(row.get("source") or row.get("type")).upper()


def original_document(row: Mapping[str, object]) -> tuple[str, object]:
    source = source_of(row)
    prefix = "nt" if source == "CDNRA" else "inv"
    number = row.get("Original document number") or row.get(f"{prefix}.ontnum" if prefix == "nt" else f"{prefix}.oinum")
    original_date = row.get("Original document date") or row.get(f"{prefix}.ontdt" if prefix == "nt" else f"{prefix}.oidt")
    return _text(number), original_date


def period_from_date(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.strftime("%m%Y")
    text = _text(value)
    for pattern in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text[:10], pattern).strftime("%m%Y")
        except ValueError:
            pass
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) == 8:
        if digits[:4].isdigit() and 2000 <= int(digits[:4]) <= 2099 and 1 <= int(digits[4:6]) <= 12:
            return f"{digits[4:6]}{digits[:4]}"
        day, month, year = digits[:2], digits[2:4], digits[4:]
        if day.isdigit() and 1 <= int(month) <= 12:
            return f"{month}{year}"
    return ""


def is_cross_fy(amendment_period: str, original_period: str) -> bool:
    try:
        return bool(original_period) and period_to_fy(amendment_period) != period_to_fy(original_period)
    except (TypeError, ValueError):
        return False


def append_note(existing: object, note: str) -> str:
    current = _text(existing)
    if not note or note in current:
        return current
    return f"{current}; {note}" if current else note


@dataclass(frozen=True)
class AmendmentTraceItem:
    invoice_number: str
    supplier_gstin: str
    supplier_name: str
    amendment_period: str
    original_period: str
    source: str
    cross_fy: bool

    def to_payload(self) -> dict[str, object]:
        return asdict(self)


def build_amendment_trace_items(
    rows: Sequence[Mapping[str, object]], selected_periods: Sequence[str],
) -> list[AmendmentTraceItem]:
    """Return amendments whose dated original period is outside the Conso selection."""
    selected = set(selected_periods)
    items: list[AmendmentTraceItem] = []
    seen: set[tuple[str, str, str, str]] = set()
    for row in rows:
        source = source_of(row)
        if source not in AMENDMENT_TYPES:
            continue
        original_number, original_date = original_document(row)
        original_period = period_from_date(original_date)
        amendment_period = _text(row.get("Period"))
        if not original_number or not original_period or original_period in selected or original_period == amendment_period:
            continue
        key = (_text(row.get("Supplier GSTIN")).upper(), original_number.upper(), amendment_period, original_period)
        if key in seen:
            continue
        seen.add(key)
        items.append(AmendmentTraceItem(
            invoice_number=_text(row.get("Invoice number")) or original_number,
            supplier_gstin=_text(row.get("Supplier GSTIN")),
            supplier_name=_text(row.get("Supplier name")),
            amendment_period=amendment_period,
            original_period=original_period,
            source=source,
            cross_fy=is_cross_fy(amendment_period, original_period),
        ))
    return items


__all__ = [
    "AmendmentTraceItem", "SECTION_16_REVIEW_NOTE", "append_note",
    "build_amendment_trace_items", "is_cross_fy", "original_document",
    "period_from_date", "source_of",
]
