from __future__ import annotations

import re
from typing import Dict, Tuple

from .matching_cache import invoice_value_gap
from .normalizer import invoice_identifier_text
from .records import RecoConfig, RecoRow

MARKER_EXACT = "exact"
MARKER_STRONG = "strong"
MARKER_PROBABLE = "probable"
MARKER_MISMATCH = "mismatch"

MARKER_DISPLAY = {
    MARKER_EXACT: "Exact",
    MARKER_STRONG: "Strong",
    MARKER_PROBABLE: "Probable",
    MARKER_MISMATCH: "Mismatch",
}

_WORST_MARKER_RANK = {
    MARKER_MISMATCH: 0,
    MARKER_PROBABLE: 1,
    MARKER_STRONG: 2,
    MARKER_EXACT: 3,
}
_PUNCT_RE = re.compile(r"[\-\/\.\s\_,;:#@]")
_TOKEN_SPLIT_RE = re.compile(r"[\-\/\.\s\_,;:#@]+")


def gap_band(diff: float, exact_tol: float, strong_tol: float, probable_tol: float) -> str:
    abs_diff = abs(diff)
    if abs_diff <= exact_tol:
        return MARKER_EXACT
    if abs_diff <= strong_tol:
        return MARKER_STRONG
    if abs_diff <= probable_tol:
        return MARKER_PROBABLE
    return MARKER_MISMATCH


def build_first_pass_markers(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> Dict[str, str]:
    invoice_marker, invoice_basis = classify_invoice_marker(row_a, row_b, config)
    markers = {
        "invoice_marker": invoice_marker,
        "invoice_match_basis": invoice_basis,
        "inv_value_marker": gap_band(
            invoice_value_gap(row_a, row_b)[0],
            config.inv_value_exact_tol,
            config.inv_value_strong_tol,
            config.inv_value_probable_tol,
        ),
        "taxable_marker": gap_band(
            row_a.taxable_value - row_b.taxable_value,
            config.taxable_exact_tol,
            config.taxable_strong_tol,
            config.taxable_probable_tol,
        ),
        "tax_marker": gap_band(
            row_a.total_tax - row_b.total_tax,
            config.tax_exact_tol,
            config.tax_strong_tol,
            config.tax_probable_tol,
        ),
    }
    if row_a.invoice_date is None or row_b.invoice_date is None:
        markers["date_marker"] = MARKER_MISMATCH
    else:
        markers["date_marker"] = gap_band(
            float((row_a.invoice_date - row_b.invoice_date).days),
            float(config.date_exact_tol_days),
            float(config.date_strong_tol_days),
            float(config.date_probable_tol_days),
        )
    # Bill and taxable value gaps only cost score points; they must not hold a pair at first-pass Probable.
    markers["first_pass_band"] = worst_marker_band(
        [
            markers["invoice_marker"],
            markers["tax_marker"],
            markers["date_marker"],
        ]
    )
    return markers


def classify_invoice_marker(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> Tuple[str, str]:
    raw_a = str(row_a.invoice_no_raw or "").strip().upper()
    raw_b = str(row_b.invoice_no_raw or "").strip().upper()
    basic_a = basic_invoice_text(raw_a)
    basic_b = basic_invoice_text(raw_b)
    if not basic_a or not basic_b:
        return MARKER_MISMATCH, "missing_identifier"
    if raw_a == raw_b:
        return MARKER_EXACT, "raw"
    if basic_a == basic_b:
        return MARKER_EXACT, "normalized"
    if row_a.invoice_no_norm and row_a.invoice_no_norm == row_b.invoice_no_norm:
        if _contains_fy_pattern(raw_a) or _contains_fy_pattern(raw_b):
            return MARKER_STRONG, "cleanup_fy"
        if _leading_zero_cleanup_equal(basic_a, basic_b):
            return MARKER_STRONG, "cleanup_leading_zeros"
        return MARKER_STRONG, "cleanup"
    if invoice_similarity(row_a, row_b) >= config.fuzzy_inv_threshold:
        return MARKER_PROBABLE, "probable_fuzzy"
    return MARKER_MISMATCH, "no_match"


def worst_marker_band(values: list[str]) -> str:
    clean = [value for value in values if value]
    if not clean:
        return MARKER_MISMATCH
    return min(clean, key=lambda value: _WORST_MARKER_RANK.get(value, -1))


def marker_display(value: str) -> str:
    return MARKER_DISPLAY.get(str(value or "").strip().lower(), "")


def basic_invoice_text(raw_value: object) -> str:
    return _PUNCT_RE.sub("", invoice_identifier_text(raw_value).upper())


def invoice_similarity(row_a: RecoRow, row_b: RecoRow) -> float:
    from difflib import SequenceMatcher

    if not row_a.invoice_no_norm or not row_b.invoice_no_norm:
        return 0.0
    return SequenceMatcher(None, row_a.invoice_no_norm, row_b.invoice_no_norm).ratio()


def _leading_zero_cleanup_equal(left: str, right: str) -> bool:
    return bool(left or right) and ((left.lstrip("0") or "0") == (right.lstrip("0") or "0"))


def _contains_fy_pattern(raw_value: str) -> bool:
    tokens = [token for token in _TOKEN_SPLIT_RE.split(str(raw_value or "").strip().upper()) if token]
    if not tokens:
        return False
    for index, token in enumerate(tokens):
        if token == "FY":
            return True
        if token.startswith("FY") or token.startswith("F"):
            suffix = token[2:] if token.startswith("FY") else token[1:]
            if not suffix or _is_year_like_token(suffix):
                return True
        if _is_full_year(token) or _is_concat_short_fy(token) or _is_concat_full_fy(token):
            return True
        prev_token = tokens[index - 1] if index > 0 else ""
        next_token = tokens[index + 1] if index + 1 < len(tokens) else ""
        if _is_short_year(token) and (_is_adjacent_year_pair(prev_token, token) or _is_adjacent_year_pair(token, next_token)):
            return True
    return False


def _is_short_year(token: str) -> bool:
    return len(token) == 2 and token.isdigit() and 17 <= int(token) <= 30


def _is_full_year(token: str) -> bool:
    return len(token) == 4 and token.isdigit() and 2017 <= int(token) <= 2030


def _is_concat_short_fy(token: str) -> bool:
    if len(token) != 4 or not token.isdigit():
        return False
    left = int(token[:2])
    right = int(token[2:])
    return 17 <= left <= 30 and right == ((left + 1) % 100)


def _is_concat_full_fy(token: str) -> bool:
    if len(token) != 8 or not token.isdigit():
        return False
    left = int(token[:4])
    right = int(token[4:])
    return 2017 <= left <= 2030 and right == left + 1


def _is_year_like_token(token: str) -> bool:
    return _is_short_year(token) or _is_full_year(token) or _is_concat_short_fy(token) or _is_concat_full_fy(token)


def _is_adjacent_year_pair(left: str, right: str) -> bool:
    if _is_full_year(left) and _is_full_year(right):
        return int(right) == int(left) + 1
    if _is_full_year(left) and _is_short_year(right):
        return int(right) == ((int(left) + 1) % 100)
    if _is_short_year(left) and _is_full_year(right):
        return int(right) == 2000 + ((int(left) + 1) % 100)
    if _is_short_year(left) and _is_short_year(right):
        return int(right) == ((int(left) + 1) % 100)
    return False


__all__ = [
    "MARKER_DISPLAY",
    "MARKER_EXACT",
    "MARKER_MISMATCH",
    "MARKER_PROBABLE",
    "MARKER_STRONG",
    "basic_invoice_text",
    "build_first_pass_markers",
    "classify_invoice_marker",
    "gap_band",
    "invoice_similarity",
    "marker_display",
    "worst_marker_band",
]
