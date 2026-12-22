"""Canonical handling for legacy and split GSTR-1 HSN JSON layouts."""

from __future__ import annotations

from typing import Any, Iterable


def hsn_entries(payload: dict) -> list[tuple[str, dict]]:
    """Return HSN rows once, tagged as Combined, B2B, or B2C.

    Older portal payloads use ``hsn.data``. Newer payloads may instead use
    ``hsn.hsn_b2b`` and ``hsn.hsn_b2c``. When both layouts are present the
    combined layout is authoritative, preventing double counting.
    """
    hsn = payload.get("hsn", {})
    if not isinstance(hsn, dict):
        return []
    combined = _dict_rows(hsn.get("data"))
    if combined:
        return [("Combined", row) for row in combined]
    return [
        *(("B2B", row) for row in _dict_rows(hsn.get("hsn_b2b"))),
        *(("B2C", row) for row in _dict_rows(hsn.get("hsn_b2c"))),
    ]


def hsn_structure_warning(payload: dict, *, tolerance: float = 0.01) -> str:
    """Describe a disagreement when combined and split HSN layouts coexist."""
    hsn = payload.get("hsn", {})
    if not isinstance(hsn, dict):
        return ""
    combined = _dict_rows(hsn.get("data"))
    split = [*_dict_rows(hsn.get("hsn_b2b")), *_dict_rows(hsn.get("hsn_b2c"))]
    if not combined or not split:
        return ""
    fields = ("txval", "iamt", "camt", "samt", "csamt")
    combined_totals = _totals(combined, fields)
    split_totals = _totals(split, fields)
    differences = [field for field in fields if abs(combined_totals[field] - split_totals[field]) > tolerance]
    if not differences:
        return ""
    labels = {"txval": "taxable", "iamt": "IGST", "camt": "CGST", "samt": "SGST", "csamt": "cess"}
    return "Both HSN layouts are present and their totals disagree for: " + ", ".join(labels[field] for field in differences)


def _dict_rows(value: Any) -> list[dict]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, dict)]


def _totals(rows: Iterable[dict], fields: tuple[str, ...]) -> dict[str, float]:
    totals = {field: 0.0 for field in fields}
    for row in rows:
        for field in fields:
            try:
                totals[field] += float(row.get(field) or 0.0)
            except (TypeError, ValueError):
                continue
    return totals
