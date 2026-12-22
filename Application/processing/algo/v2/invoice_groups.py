"""Business rules for consolidating several register lines into one invoice."""
from __future__ import annotations

from datetime import date
from typing import Mapping, Sequence

import pandas as pd

from .prologue_models import TOTAL_TAX_SUPPLIED_COLUMN
from .prologue_review_support import to_text

TAX_COLUMNS = ("IGST", "CGST", "SGST", "Cess", "Total Tax")


def invoice_date_options(records: pd.DataFrame) -> dict[str, object]:
    """Describe source dates without choosing one implicitly."""
    values = sorted({value for value in records.get("Invoice Date", pd.Series(dtype="object")) if isinstance(value, date)})
    blank_count = sum(1 for value in records.get("Invoice Date", pd.Series(dtype="object")) if _blank(value))
    return {
        "available_dates": [value.isoformat() for value in values],
        "has_blank_dates": bool(blank_count),
        "requires_date_selection": len(values) > 1 or (len(values) == 1 and blank_count > 0),
    }


def resolve_invoice_date(records: pd.DataFrame, selection: str | None) -> object:
    """Return only an existing source date, or blank when explicitly selected."""
    options = invoice_date_options(records)
    dates = [pd.Timestamp(value).date() for value in options["available_dates"]]
    normalized = str(selection or "").strip().lower()
    if not options["requires_date_selection"]:
        return dates[0] if dates else pd.NA
    if len(dates) > 1 and normalized in {"earliest", "latest"}:
        return dates[0] if normalized == "earliest" else dates[-1]
    if len(dates) == 1 and options["has_blank_dates"] and normalized == "available":
        return dates[0]
    if options["has_blank_dates"] and normalized == "blank":
        return pd.NA
    raise ValueError("Choose a retained invoice date before merging rows with different or blank dates.")


def selected_invoice_columns(*, aggregate_taxable_value: bool, aggregate_taxes: bool, aggregate_invoice_value: bool) -> tuple[str, ...]:
    columns: list[str] = []
    if aggregate_taxable_value:
        columns.append("Taxable value")
    if aggregate_taxes:
        columns.extend(TAX_COLUMNS)
    if aggregate_invoice_value:
        columns.append("Invoice Value")
    return tuple(columns)


def consolidate_invoice_rows(
    working: pd.DataFrame,
    subset: pd.DataFrame,
    *,
    aggregate_taxable_value: bool,
    aggregate_taxes: bool,
    aggregate_invoice_value: bool,
    date_selection: str | None = None,
) -> tuple[object, tuple[str, ...]]:
    """Apply declared consolidation rules to the first source row only."""
    base = subset.index[0]
    columns = selected_invoice_columns(
        aggregate_taxable_value=aggregate_taxable_value,
        aggregate_taxes=aggregate_taxes,
        aggregate_invoice_value=aggregate_invoice_value,
    )
    for column in columns:
        if column in subset.columns:
            if column in {"IGST", "CGST", "SGST", "Cess"} and subset[column].map(_blank).all():
                working.at[base, column] = pd.NA
                continue
            working.at[base, column] = round(float(pd.to_numeric(subset[column], errors="coerce").fillna(0).sum()), 2)
    if aggregate_taxes and TOTAL_TAX_SUPPLIED_COLUMN in subset:
        working.at[base, TOTAL_TAX_SUPPLIED_COLUMN] = bool(subset[TOTAL_TAX_SUPPLIED_COLUMN].any())
    if "Invoice Date" in working.columns:
        working.at[base, "Invoice Date"] = resolve_invoice_date(subset, date_selection)
    return base, columns


def source_row_text(records: pd.DataFrame, row_id_column: str) -> str:
    return ", ".join(str(int(value)) for value in records[row_id_column].tolist())


def _blank(value: object) -> bool:
    try:
        return value is None or bool(pd.isna(value)) or not to_text(value).strip()
    except Exception:
        return value is None
