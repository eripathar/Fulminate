"""Derived filing-status checks for downloaded GSTR-3B JSON payloads."""

from __future__ import annotations

from typing import Any


def derive_gstr3b_filing_status(payload: Any) -> str:
    """Return ``FILED`` only for a completed tax-payment payload with a debit ID."""
    if not isinstance(payload, dict):
        return "DRAFT"

    tax_payable = payload.get("tax_payable")
    data = tax_payable.get("data") if isinstance(tax_payable, dict) else None
    if not isinstance(data, dict) or data.get("status") != 2:
        return "DRAFT"

    return "FILED" if _contains_non_empty_debit_id(data.get("returnsDbCdredList")) else "DRAFT"


def _contains_non_empty_debit_id(value: Any) -> bool:
    if isinstance(value, dict):
        debit_id = value.get("debit_id")
        if debit_id is not None and str(debit_id).strip():
            return True
        return any(_contains_non_empty_debit_id(child) for child in value.values())
    if isinstance(value, list):
        return any(_contains_non_empty_debit_id(child) for child in value)
    return False
