"""Financial conservation controls for invoice grouping."""
from __future__ import annotations

from typing import Sequence

import pandas as pd

from .invoice_groups import selected_invoice_columns


def validate_invoice_conservation(
    before: pd.DataFrame,
    after: pd.DataFrame,
    *,
    aggregate_taxable_value: bool,
    aggregate_taxes: bool,
    aggregate_invoice_value: bool,
) -> None:
    """Reject a merge if any user-selected financial field loses a paisa."""
    fields = selected_invoice_columns(
        aggregate_taxable_value=aggregate_taxable_value,
        aggregate_taxes=aggregate_taxes,
        aggregate_invoice_value=aggregate_invoice_value,
    )
    failures: list[str] = []
    for field in fields:
        if field not in before.columns or field not in after.columns:
            continue
        old = _total(before[field])
        new = _total(after[field])
        difference = round(new - old, 2)
        if abs(difference) >= 0.01:
            failures.append(f"{field}: before ₹{old:,.2f}, after ₹{new:,.2f}, difference ₹{difference:,.2f}")
    if failures:
        raise ValueError("Invoice grouping did not conserve selected amounts. " + " | ".join(failures))


def _total(values: pd.Series) -> float:
    return round(float(pd.to_numeric(values, errors="coerce").fillna(0).sum()), 2)
