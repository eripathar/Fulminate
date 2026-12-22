"""Small text/note helpers shared by prologue review operations."""

from __future__ import annotations

from typing import Sequence


def merge_notes(values: Sequence[object]) -> str:
    seen: set[str] = set()
    merged: list[str] = []
    for value in values:
        for part in [chunk.strip() for chunk in to_text(value).split(";") if chunk.strip()]:
            if part not in seen:
                seen.add(part)
                merged.append(part)
    return "; ".join(merged)


def join_notes(existing: object, new_note: str) -> str:
    current, addition = to_text(existing).strip(), to_text(new_note).strip()
    if not current:
        return addition
    return current if not addition or addition in [chunk.strip() for chunk in current.split(";") if chunk.strip()] else f"{current}; {addition}"


def build_aggregation_note(
    row_count: int,
    include_invoice_date: bool,
    aggregate_taxable_value: bool,
    aggregate_taxes: bool,
    aggregate_invoice_value: bool,
    group_basis: str,
) -> str:
    owner_text = "GSTIN" if str(group_basis).strip().lower() == "gstin" else "party name"
    key_text = f"{owner_text} + Invoice number + Invoice date" if include_invoice_date else f"{owner_text} + Invoice number"
    field_labels: list[str] = []
    if aggregate_taxable_value:
        field_labels.append("taxable value")
    if aggregate_taxes:
        field_labels.append("taxes")
    if aggregate_invoice_value:
        field_labels.append("invoice value")
    if not field_labels:
        return f"Aggregated {int(row_count)} rows by {key_text}"
    return f"Aggregated {int(row_count)} rows by {key_text} ({', '.join(field_labels)})"


def to_text(value: object) -> str:
    return "" if value is None else str(value)
