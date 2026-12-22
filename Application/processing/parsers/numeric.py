from __future__ import annotations

import re
from math import isfinite
from typing import Any


_DECIMAL_AMOUNT = re.compile(r"-?(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.\d+)?")


def verified_amount(value: object) -> float | None:
    """Read a finite amount while preserving the distinction between zero and missing data."""
    if isinstance(value, str):
        value = value.strip()
        if not _DECIMAL_AMOUNT.fullmatch(value):
            return None
        value = value.replace(",", "")
    elif isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        amount = float(value)
    except OverflowError:
        return None
    return amount if isfinite(amount) else None


def to_float(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace(" ", "").strip()
        if not cleaned:
            return 0.0
        try:
            return float(cleaned)
        except ValueError:
            return 0.0
    return 0.0
