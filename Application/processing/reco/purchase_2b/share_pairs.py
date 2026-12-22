"""Matched Purchase-vs-2B pairs that still differ, read from full_reco for Share. No matching or Excel edits.

Exported status is the final state. Variances/Matches are display text and are never parsed; every
difference is recomputed from the side-by-side values, rounded to paise, against a named threshold.
"""
from __future__ import annotations

from decimal import Decimal

from Application.business_rules.gstin_validation import validate_supplier_gstin
from .doc_types import B2B
from .share_reader import _amount, _date, _sheet_rows, _supplier_names, text
from .share_renderer import supplier_key

# Local copies of the engine tiers (algo.v2.defaults pulls in the whole engine); a parity test guards them.
TIER_EXACT, TIER_STRONG, TIER_PROBABLE, TIER_MISMATCH = "Exact", "Strong", "Probable", "Mismatch"
PAIR_TIERS = {tier.casefold(): tier for tier in (TIER_STRONG, TIER_PROBABLE, TIER_MISMATCH)}
UNMATCHED_STATUSES = {"in books, not in 2b", "in 2b, not in books"}
IMPORT_SOURCES = {"IMPG", "IMPGSEZ"}
MATERIAL_AMOUNT = Decimal("1.00")  # A rupee or more is worth a letter; smaller gaps are rounding.
TOTAL_TAX_BASIS = "total tax"
SIDES = {"books": "books", "two_b": "2b"}
TAXABLE = {"books": ("books taxbl. val.",), "two_b": ("2b taxable. val.", "2b taxbl. val.")}
HEADS = (("igst", "IGST"), ("cgst", "CGST"), ("sgst", "SGST"), ("cess", "Cess"))
NAME_SUFFIXES = (" (from Books)", " (from 2B)")
PAISE = Decimal("0.01")


def _identity(value):
    """Invoice numbers differ only when more than case or spacing differs."""
    return "".join(text(value).split()).casefold()


def _cents(value):
    return None if value is None else value.quantize(PAISE)


def _name(value):
    name = text(value)
    for suffix in NAME_SUFFIXES:
        name = name.removesuffix(suffix)
    return name.strip()


def _first(row, keys):
    return next((row[key] for key in keys if key in row), None)


def _tax(row, side, books_total_basis):
    """Use the effective Books total when applicable, otherwise compare supplied tax heads."""
    prefix = SIDES[side]
    books_total = _cents(_amount(row.get("books total tax"))) if side == "books" else None
    if side == "books" and books_total_basis:
        return books_total, None
    heads = {label: _cents(value) for key, label in HEADS
             if (value := _amount(row.get(f"{prefix} {key}"))) is not None}
    total = sum(heads.values(), Decimal("0.00")) if len(heads) == len(HEADS) else None
    # Current exports carry both total columns and omit the basis audit column.
    if (not text(row.get("selected tax basis")) and "2b total tax" in row and books_total is not None
            and all(f"books {key}" in row for key, _ in HEADS)
            and (not heads or books_total != sum(heads.values(), Decimal("0.00")))):
        return books_total, None
    return total, heads


def _differences(row, books_total_basis):
    differences, unavailable = [], False
    numbers = {side: text(row.get(f"{SIDES[side]} inv. no.")) for side in SIDES}
    if _identity(numbers["books"]) != _identity(numbers["two_b"]):
        differences.append({"label": "Inv. No.", "books": numbers["books"], "two_b": numbers["two_b"], "difference": None})
    dates = {side: _date(row.get(f"{SIDES[side]} inv. dt.")) for side in SIDES}
    if all(dates.values()) and dates["books"] != dates["two_b"]:
        differences.append({"label": "Date", "books": dates["books"], "two_b": dates["two_b"], "difference": None})
    gstins = {side: text(row.get(f"{SIDES[side]} gstin")).upper() for side in SIDES}
    if gstins["books"] != gstins["two_b"]:
        differences.append({"label": "GSTIN", "books": gstins["books"] or "(blank)", "two_b": gstins["two_b"] or "(blank)", "difference": None})

    def amount(label, books, two_b):
        nonlocal unavailable
        if books is None or two_b is None:
            unavailable = unavailable or books is not None or two_b is not None
            return
        if abs(books - two_b) >= MATERIAL_AMOUNT:
            differences.append({"label": label, "books": books, "two_b": two_b, "difference": books - two_b})

    amount("Taxable Value", _cents(_amount(_first(row, TAXABLE["books"]))), _cents(_amount(_first(row, TAXABLE["two_b"]))))
    (books_gst, books_heads), (two_b_gst, two_b_heads) = _tax(row, "books", books_total_basis), _tax(row, "two_b", False)
    amount("GST", books_gst, two_b_gst)
    if books_heads is not None and two_b_heads is not None:
        gaps = {label: books_heads[label] - two_b_heads[label] for label in books_heads if label in two_b_heads}
        material = [label for label, gap in gaps.items() if abs(gap) >= MATERIAL_AMOUNT]
        signs = {gap > 0 for gap in gaps.values() if gap}
        total_hidden = books_gst is not None and two_b_gst is not None and abs(books_gst - two_b_gst) < MATERIAL_AMOUNT
        # Heads are listed when their gaps offset each other, which a GST total alone would conceal.
        if material and (len(signs) > 1 or total_hidden or books_gst is None or two_b_gst is None):
            for label in material:
                amount(label, books_heads[label], two_b_heads[label])
        unavailable |= books_heads.keys() != two_b_heads.keys()
    amount("Inv. Value", _cents(_amount(row.get("books inv. val."))), _cents(_amount(row.get("2b inv. val."))))
    return differences, unavailable, gstins


def _doc_type(row):
    raw = text(row.get("books document type"))
    if not raw and text(row.get("2b src")).upper() in {"B2B", "B2BA"}:
        return B2B
    return raw


def _client_only(row, gstins):
    if any(gstin and not validate_supplier_gstin(gstin).is_valid for gstin in gstins.values()):
        return True
    if any(gstins.values()):
        return gstins["books"] != gstins["two_b"]
    keys = []
    for side, prefix in SIDES.items():
        name = text(row.get(f"{prefix} supplier name"))
        # The exporter can display the other side's name as a fallback.
        keys.append(supplier_key({"gstin": "", "supplier": "" if name.endswith(NAME_SUFFIXES) else name}, side))
    return keys[0] != keys[1]


def _require_columns(headers, rows, sheet):
    missing = [name for name in ("books inv. no.", "2b inv. no.", "books inv. dt.", "2b inv. dt.", "books gstin", "2b gstin",
                                 "2b src", "2b igst", "2b cgst", "2b sgst") if name not in headers]
    books_heads = all(f"books {key}" in headers for key in ("igst", "cgst", "sgst"))
    if not books_heads and "books total tax" not in headers:
        missing.append("books igst/cgst/sgst or books total tax")
    if "books total tax" not in headers and any(text(row.get("selected tax basis")).casefold() == TOTAL_TAX_BASIS for row in rows):
        missing.append("books total tax")
    if missing:
        raise ValueError(f"{sheet}: missing headers needed for Mismatches: {', '.join(missing)}.")


def read_pairs(book):
    """Pairs with at least one material difference, in workbook order, plus non-sensitive warnings."""
    sheet = next((name for name in book.sheetnames if name.casefold() == "full_reco"), None)
    if not sheet:
        raise ValueError("Mismatches need the full_reco worksheet, which this workbook does not have.")
    headers, raw_rows = _sheet_rows(book[sheet])
    status_key = next((key for key in ("match status", "algo tier") if key in headers), None)
    if not status_key:
        raise ValueError(f"{sheet}: missing the Match Status (or Algo Tier) column needed for Mismatches.")
    raw_rows = list(raw_rows)
    _require_columns(headers, raw_rows, sheet)
    legacy_books_total = not any(f"books {key}" in headers for key, _ in HEADS)
    names = _supplier_names(book)
    pairs, imports, unknown = [], 0, 0
    incomplete_pairs = 0
    for row in raw_rows:
        status = text(row.get(status_key)).casefold()
        if status in UNMATCHED_STATUSES or status == TIER_EXACT.casefold():
            continue
        if status not in PAIR_TIERS:
            unknown += 1
            continue
        if text(row.get("2b src")).upper() in IMPORT_SOURCES:
            imports += 1
            continue
        books_total_basis = text(row.get("selected tax basis")).casefold() == TOTAL_TAX_BASIS or legacy_books_total
        differences, unavailable, gstins = _differences(row, books_total_basis)
        if not differences:
            if unavailable:
                incomplete_pairs += 1
            continue
        gstin = gstins["two_b"] or gstins["books"]
        supplier = (names.get(gstin) or _name(row.get("2b supplier name")) or _name(row.get("books supplier name"))
                    or _name(row.get("party name")))
        pairs.append({
            "gstin": gstin, "supplier": supplier, "doc_type": _doc_type(row), "tier": PAIR_TIERS[status],
            "client_only": _client_only(row, gstins),
            "books": {"invoice_no": text(row.get("books inv. no.")), "date": _date(row.get("books inv. dt.")), "gstin": gstins["books"]},
            "two_b": {"invoice_no": text(row.get("2b inv. no.")), "date": _date(row.get("2b inv. dt.")), "gstin": gstins["two_b"]},
            "differences": differences, "unavailable": unavailable,
        })
    warnings = []
    if imports:
        warnings.append(f"{imports} import (IMPG) pair(s) were left out of Mismatches.")
    if unknown:
        warnings.append(f"{unknown} full_reco row(s) with an unrecognised status were left out of Mismatches.")
    if incomplete_pairs:
        warnings.append(f"{incomplete_pairs} pair(s) could not be fully compared due to missing values. Review full_reco.")
    return book[sheet].title, pairs, warnings
