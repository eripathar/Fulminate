"""Direction-neutral input preparation for Random Reco."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

import pandas as pd

from Application.processing.reco.common.minimal_register import get_minimal_profile

_NUMERIC_COLUMNS = ("Taxable value", "IGST", "CGST", "SGST", "Cess", "Invoice Value", "Total Tax")
_FINGERPRINT_COLUMNS = ("Supplier GSTIN", "Invoice number", "Invoice Date", "Document type", *_NUMERIC_COLUMNS)
_PRESERVED_COLUMNS = (
    "Supplier GSTIN", "Supplier name", "Invoice number", "Invoice Date", "Document type",
    "Taxable value", "IGST", "CGST", "SGST", "Cess", "Invoice Value", "Total Tax",
    "_tax_basis_type", "_tax_head_sum", "_tax_basis_variance", "_authoritative_total_tax",
    "_tax_total_only", "_tax_heads_all_blank", "Prologue Note",
)


@dataclass(frozen=True)
class CanonicalRandomSources:
    anchor_df: pd.DataFrame
    satellite_df: pd.DataFrame
    anchor_label: str
    satellite_label: str
    anchor_origin: str


def normalize_negative_amounts(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    working = df.copy()
    negative_mask = pd.Series(False, index=working.index)
    for column in _NUMERIC_COLUMNS:
        if column not in working.columns:
            continue
        numeric = pd.to_numeric(working[column], errors="coerce")
        negative_mask |= numeric.lt(0).fillna(False)
        working[column] = numeric.abs().where(numeric.notna(), working[column])
    return working, int(negative_mask.sum())


def select_canonical_sources(
    first_df: pd.DataFrame,
    first_label: str,
    second_df: pd.DataFrame,
    second_label: str,
) -> CanonicalRandomSources:
    """Use one stable direction regardless of the file upload order."""
    first_key = (get_minimal_profile(first_df) is None, len(first_df.index), _dataset_fingerprint(first_df))
    second_key = (get_minimal_profile(second_df) is None, len(second_df.index), _dataset_fingerprint(second_df))
    if first_key <= second_key:
        return CanonicalRandomSources(first_df, second_df, first_label, second_label, "anchor")
    return CanonicalRandomSources(second_df, first_df, second_label, first_label, "satellite_1")


def to_satellite_rows(df: pd.DataFrame, *, satellite_label: str) -> list[dict[str, object]]:
    """Retain every matching-relevant value when adapting a manual source to 2B shape."""
    rows: list[dict[str, object]] = []
    for source_row in df.to_dict("records"):
        row = {column: source_row.get(column, "") for column in _PRESERVED_COLUMNS}
        row["source"] = satellite_label
        row["_manual_satellite"] = True
        rows.append(row)
    return rows


def _dataset_fingerprint(df: pd.DataFrame) -> str:
    rows = []
    for row in df.reindex(columns=_FINGERPRINT_COLUMNS, fill_value="").to_dict("records"):
        rows.append("\x1f".join(_normalized_value(row.get(column)) for column in _FINGERPRINT_COLUMNS))
    return sha256("\x1e".join(sorted(rows)).encode("utf-8")).hexdigest()


def _normalized_value(value: object) -> str:
    if value is None or (not isinstance(value, str) and bool(pd.isna(value))):
        return ""
    return str(value).strip().upper()


__all__ = ["CanonicalRandomSources", "normalize_negative_amounts", "select_canonical_sources", "to_satellite_rows"]
