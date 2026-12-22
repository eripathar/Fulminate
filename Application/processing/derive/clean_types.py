"""Convert canonical fields to typed values and compute row-state helpers."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime
from typing import Any

import pandas as pd

from ..core.exceptions import StageIsolationError

_NUMERIC_COLUMNS = (
    "document_value",
    "taxable_value",
    "rate",
    "igst",
    "cgst",
    "sgst",
    "cess",
)
_DATE_COLUMNS = ("invoice_date",)
_HELPER_PREFIXES = ("_mk_", "_rs_", "_fl_")


def _require_locked_frame(df: pd.DataFrame) -> None:
    if not bool(df.attrs.get("source_locked")):
        raise StageIsolationError(
            "clean_types requires parser-locked DataFrames",
            reason_code="DERIVE_SOURCE_UNLOCKED",
        )
    if not str(df.attrs.get("file_id", "")).strip():
        raise StageIsolationError(
            "clean_types requires df.attrs['file_id']",
            reason_code="DERIVE_FILE_ID_MISSING",
        )


def _source_string_columns(df: pd.DataFrame) -> list[str]:
    columns: list[str] = []
    for column in df.columns:
        if column.startswith(_HELPER_PREFIXES):
            continue
        series = df[column]
        if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
            columns.append(column)
    return columns


def _series_values(series: pd.Series) -> list[Any]:
    values: list[Any] = []
    for value in series.tolist():
        if pd.isna(value):
            values.append(None)
        else:
            values.append(value)
    return values


def _serialize_value(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        if math.isnan(value):
            return None
        return float(value)
    return value


def _row_hash(row: pd.Series) -> str:
    payload = {
        column: _serialize_value(value)
        for column, value in sorted(row.items())
        if not column.startswith(_HELPER_PREFIXES)
    }
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def clean_types(df: pd.DataFrame) -> pd.DataFrame:
    _require_locked_frame(df)
    original = df.copy(deep=True)
    original.attrs = dict(df.attrs)
    frame = df.copy(deep=True)
    frame.attrs = dict(df.attrs)

    string_columns = _source_string_columns(original)
    before_strings = {column: _series_values(original[column]) for column in string_columns}

    for column in _DATE_COLUMNS:
        if column in frame.columns:
            frame[column] = pd.to_datetime(frame[column], errors="coerce", dayfirst=True)

    if "invoice_date" not in frame.columns and "document_date" in frame.columns:
        frame["invoice_date"] = pd.to_datetime(frame["document_date"], errors="coerce", dayfirst=True)

    for column in _NUMERIC_COLUMNS:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("float64")

    frame["_rs_row_hash"] = frame.apply(_row_hash, axis=1)

    for column in string_columns:
        if _series_values(frame[column]) != before_strings[column]:
            raise StageIsolationError(
                f"Source string column changed during clean_types: {column}",
                reason_code="DERIVE_SOURCE_STRING_MUTATION",
                details={"column": column},
            )
    return frame
