"""Build match-key helper columns without mutating source values."""

from __future__ import annotations

import re

import pandas as pd

from ..core.exceptions import StageIsolationError

_ALNUM_RE = re.compile(r"[^A-Z0-9]+")


def _require_locked_frame(df: pd.DataFrame) -> None:
    if not bool(df.attrs.get("source_locked")):
        raise StageIsolationError(
            "Derive requires parser-locked DataFrames",
            reason_code="DERIVE_SOURCE_UNLOCKED",
        )
    required = {"period", "file_id", "record_source"}
    missing = sorted(column for column in required if column not in df.columns)
    if missing:
        raise StageIsolationError(
            f"Derive missing required columns: {', '.join(missing)}",
            reason_code="DERIVE_MISSING_COLUMNS",
            details={"missing": missing},
        )


def _normalize_key(value: object) -> str:
    text = "" if value is None else str(value).strip().upper()
    return _ALNUM_RE.sub("", text)


def build_match_keys(df: pd.DataFrame) -> pd.DataFrame:
    _require_locked_frame(df)
    frame = df.copy(deep=True)
    frame.attrs = dict(df.attrs)
    frame["_mk_supplier"] = frame.get("gstin", pd.Series(dtype="object")).map(_normalize_key)
    frame["_mk_invoice"] = frame.get("document_no", pd.Series(dtype="object")).map(_normalize_key)
    frame["_mk_period"] = frame["period"].map(_normalize_key)
    return frame
