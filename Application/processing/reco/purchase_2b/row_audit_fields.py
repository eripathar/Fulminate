from __future__ import annotations

from typing import Iterable

from Application.processing.algo.v2.pass1_markers import marker_display
from Application.processing.algo.v2.records import Signal

IDENTICAL_TWO_B_NOTE = "Another identical bill"

AUDIT_COLUMNS = [
    "Invoice Marker",
    "Invoice Match Basis",
    "Inv. Value Marker",
    "Taxable Marker",
    "Tax Marker",
    "Date Marker",
]


def build_audit_columns(
    *,
    invoice_marker_band: str,
    invoice_match_basis: str,
    inv_value_marker_band: str,
    taxable_marker_band: str,
    tax_marker_band: str,
    date_marker_band: str,
) -> dict[str, object]:
    return {
        "Invoice Marker": marker_display(invoice_marker_band),
        "Invoice Match Basis": render_invoice_basis(invoice_match_basis),
        "Inv. Value Marker": marker_display(inv_value_marker_band),
        "Taxable Marker": marker_display(taxable_marker_band),
        "Tax Marker": marker_display(tax_marker_band),
        "Date Marker": marker_display(date_marker_band),
    }


def blank_audit_columns() -> dict[str, object]:
    return {column: "" for column in AUDIT_COLUMNS}


def build_status_detail_summary(
    *,
    books_invoice_no: str,
    two_b_invoice_no: str,
    signals: Iterable[Signal],
    invoice_marker_band: str,
    invoice_match_basis: str,
    inv_value_marker_band: str,
    taxable_marker_band: str,
    tax_marker_band: str,
    date_marker_band: str,
) -> str:
    parts = [
        _invoice_summary(invoice_marker_band, invoice_match_basis, books_invoice_no, two_b_invoice_no),
        _marker_summary("Inv. Value", inv_value_marker_band),
        _marker_summary("Taxable", taxable_marker_band),
        _marker_summary("Tax", tax_marker_band),
        _marker_summary("Date", date_marker_band),
        _name_summary(list(signals)),
    ]
    return " | ".join(part for part in parts if part) or "Algorithm-reviewed match"


def render_invoice_basis(value: str) -> str:
    mapping = {
        "raw": "Raw",
        "normalized": "Normalise",
        "cleanup": "Cleanup",
        "cleanup_fy": "Cleanup - FY",
        "cleanup_leading_zeros": "Cleanup - Leading zeros",
        "cleanup_suffix_prefix": "Cleanup - Suffix/Prefix",
        "probable_fuzzy": "Probable - Fuzzy",
        "no_match": "No match",
        "irn": "IRN",
    }
    return mapping.get(str(value or "").strip().lower(), str(value or "").strip())


def _invoice_summary(invoice_marker_band: str, invoice_match_basis: str, books_invoice_no: str, two_b_invoice_no: str) -> str:
    basis = str(invoice_match_basis or "").strip().lower()
    books_text = str(books_invoice_no or "").strip()
    two_b_text = str(two_b_invoice_no or "").strip()
    values_text = f"(Books: {books_text or '-'} | 2B: {two_b_text or '-'})"
    if basis == "raw":
        return "Inv No. Exact - Raw"
    if basis == "normalized":
        return "Inv No. Exact - Normalise"
    if basis.startswith("cleanup"):
        return f"Inv No. {render_invoice_basis(basis)} {values_text}".replace("Inv No. Cleanup -", "Inv No. Cleanup -")
    if basis == "probable_fuzzy":
        return f"Inv No. Probable - Fuzzy {values_text}"
    if marker_display(invoice_marker_band):
        return f"Inv No. {marker_display(invoice_marker_band)} {values_text}"
    return ""


def _marker_summary(label: str, marker_band: str) -> str:
    band = marker_display(marker_band)
    if not band:
        return ""
    if band == "Mismatch":
        return f"{label} Beyond"
    return f"{label} {band}"


def _name_summary(signals: list[Signal]) -> str:
    signal = next((item for item in signals if item.name.startswith("NAME_") and item.weight > 0), None)
    if signal is None:
        return ""
    if signal.name == "NAME_EXACT":
        return "Name match"
    detail = str(signal.detail or "").strip()
    return "Name similar" if not detail else f"Name similar ({detail.replace(' similar', '')})"


__all__ = [
    "AUDIT_COLUMNS",
    "IDENTICAL_TWO_B_NOTE",
    "blank_audit_columns",
    "build_audit_columns",
    "build_status_detail_summary",
    "render_invoice_basis",
]
