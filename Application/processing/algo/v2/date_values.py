"""Shared date coercion for reconciliation imports."""
from __future__ import annotations

from datetime import date, datetime
import re

import pandas as pd


_ISO_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}(?:$|[T\s])")


def parse_reco_date(value: object) -> date | None:
    if value is None:
        return None
    try:
        if bool(pd.isna(value)):
            return None
    except Exception:
        pass
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = pd.to_datetime(float(value), unit="D", origin="1899-12-30", errors="coerce")
    else:
        text = str(value).strip()
        if _ISO_DATE_PREFIX.match(text):
            try:
                return date.fromisoformat(text[:10])
            except ValueError:
                return None
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=True)
    return None if pd.isna(parsed) else parsed.date()
