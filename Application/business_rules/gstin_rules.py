from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from .gstin_repair import GstinCorrectionSuggestion, repair_gstin_ocr, tolerate_gstin
from .gstin_validation import (
    GstinValidationResult,
    PanValidationResult,
    ValidationIssue,
    get_state_name,
    is_valid_state_code,
    normalize_gstin,
    normalize_pan,
    normalize_text,
    validate_gstin,
    validate_pan,
)

GSTIN_HEADER_TOKENS = frozenset({
    "GSTIN", "GSTIN/UIN", "GSTIN/UIN/TEMPORARY ID", "GST NUMBER",
    "GST NO", "GST NO.", "GST NO:", "GST NUMBER.",
})


@dataclass(frozen=True)
class GstinInputReview:
    valid: list[str]
    invalid: list[GstinValidationResult]
    suggestions: list[GstinCorrectionSuggestion]
    duplicates: list[str]
    ignored_headers: int = 0


def is_gstin_header(value: object) -> bool:
    return normalize_text(value) in GSTIN_HEADER_TOKENS


def extract_gstins_from_text(text: object, *, max_changes: int = 2) -> list[str]:
    compact = re.sub(r"[\s\-_/:]+", "", str(text or "").upper())
    found: list[str] = []
    for candidate in re.findall(r"[A-Z0-9]{15}", compact):
        result = validate_gstin(candidate)
        suggestion = None if result.is_valid else repair_gstin_ocr(candidate, max_changes=max_changes)
        value = result.gstin if result.is_valid else suggestion.corrected if suggestion else ""
        if value and value not in found:
            found.append(value)
    return found


def gstin_to_pan(value: object) -> str | None:
    result = validate_gstin(value)
    return result.pan if result.is_valid else None


def review_gstin_inputs(values: Iterable[object], *, max_changes: int = 2) -> GstinInputReview:
    valid: list[str] = []
    invalid: list[GstinValidationResult] = []
    suggestions: list[GstinCorrectionSuggestion] = []
    duplicates: list[str] = []
    seen: set[str] = set()
    ignored_headers = 0
    for value in values:
        if is_gstin_header(value):
            ignored_headers += 1
            continue
        normalized = normalize_gstin(value)
        if not normalized:
            continue
        result = validate_gstin(normalized)
        if result.is_valid:
            if result.gstin in seen and result.gstin not in duplicates:
                duplicates.append(result.gstin)
            elif result.gstin not in seen:
                seen.add(result.gstin)
                valid.append(result.gstin)
            continue
        suggestion = repair_gstin_ocr(normalized, max_changes=max_changes)
        if suggestion:
            suggestions.append(suggestion)
        else:
            invalid.append(result)
    return GstinInputReview(valid, invalid, suggestions, duplicates, ignored_headers)


__all__ = [
    "GstinCorrectionSuggestion", "GstinInputReview", "GstinValidationResult",
    "PanValidationResult", "ValidationIssue", "extract_gstins_from_text",
    "get_state_name", "gstin_to_pan", "is_valid_state_code", "normalize_gstin",
    "normalize_pan", "repair_gstin_ocr", "review_gstin_inputs", "tolerate_gstin",
    "validate_gstin", "validate_pan",
]
