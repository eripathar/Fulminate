"""Purchase-vs-2B document-type classification and matching policy."""
from __future__ import annotations

import re
from collections.abc import Mapping

B2B = "B2B"
CREDIT_NOTE = "CREDIT NOTE"
DEBIT_NOTE = "DEBIT NOTE"
OTHER = "OTHER"
INITIAL_MATCH_TYPES = (B2B, CREDIT_NOTE, DEBIT_NOTE)
RECOGNIZED_TYPES = frozenset(INITIAL_MATCH_TYPES)
TALLY_NOTE_TYPE_EVIDENCE = "Tally CDN type detected from Note Type:"


def books_doc_type(row: Mapping[str, object]) -> str:
    value = _text(row.get("Document type")).upper()
    if value in {B2B, "INV", "INVOICE"}:
        return B2B
    if value in {"C", "CN", "CR", CREDIT_NOTE}:
        return CREDIT_NOTE
    if value in {"D", "DN", "DR", DEBIT_NOTE}:
        return DEBIT_NOTE
    return OTHER


def two_b_doc_type(row: Mapping[str, object]) -> str:
    if bool(row.get("_manual_satellite")):
        return books_doc_type({"Document type": row.get("Document type")})
    source = _text(row.get("source")).upper()
    if source in {"2B", "B2B", "B2BA"}:
        # Amendment preparation selects final rows and holds unresolved chains
        # before this document-type classifier is called.
        return B2B
    if source in {"CDNR", "CDNRA"}:
        return books_doc_type({"Document type": row.get("Document type")})
    # Preserve compatibility for manually supplied rows without a source label.
    if not source:
        return books_doc_type({"Document type": row.get("Document type")})
    return OTHER


def types_differ(books_row: Mapping[str, object], two_b_row: Mapping[str, object]) -> bool:
    books_type = books_doc_type(books_row)
    two_b_type = two_b_doc_type(two_b_row)
    return books_type in RECOGNIZED_TYPES and two_b_type in RECOGNIZED_TYPES and books_type != two_b_type


def tally_note_type(value: object) -> str:
    """Read a Tally note label, including a named voucher such as GST Debit Note."""
    label = " ".join(_text(value).upper().split())
    standard_type = books_doc_type({"Document type": label})
    if standard_type in (CREDIT_NOTE, DEBIT_NOTE):
        return standard_type
    if label in {"CREDIT", "DEBIT"}:
        return f"{label} NOTE"
    found = set(re.findall(r"\b(CREDIT|DEBIT) NOTES?\b", label))
    return f"{found.pop()} NOTE" if len(found) == 1 else OTHER


def _text(value: object) -> str:
    return str(value or "").strip()


__all__ = ["B2B", "CREDIT_NOTE", "DEBIT_NOTE", "OTHER", "INITIAL_MATCH_TYPES", "RECOGNIZED_TYPES", "books_doc_type", "two_b_doc_type", "types_differ"]
