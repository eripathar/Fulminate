"""Small EWB-specific rule helpers layered over the shared threshold engines."""

from __future__ import annotations

from typing import Mapping


def is_service_hsn(value: object) -> bool:
    return str(value or "").strip().startswith("99")


def is_cancelled_ewb(row: Mapping[str, object]) -> bool:
    return str(row.get("status") or "").strip().casefold() == "cancelled"


def is_nonstandard_ewb(row: Mapping[str, object]) -> bool:
    return not bool(row.get("Primary Reco"))


def should_count_ewb_in_active_totals(row: Mapping[str, object]) -> bool:
    return (
        not is_cancelled_ewb(row)
        and str(row.get("Counted in Totals") or "").strip() == "Yes"
        and bool(row.get("Department Scope"))
    )


__all__ = [
    "is_cancelled_ewb",
    "is_nonstandard_ewb",
    "is_service_hsn",
    "should_count_ewb_in_active_totals",
]
