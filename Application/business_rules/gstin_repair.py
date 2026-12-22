from __future__ import annotations

from dataclasses import dataclass

from .gstin_validation import normalize_gstin, validate_gstin

_DIGIT_FIXES = {"O": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8"}
_ALPHA_FIXES = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B", "<": "K"}
_DIGIT_POSITIONS = frozenset({0, 1, 7, 8, 9, 10})
_ALPHA_POSITIONS = frozenset({2, 3, 4, 5, 6, 11})


@dataclass(frozen=True)
class GstinCorrectionSuggestion:
    raw: str
    original: str
    corrected: str
    changes: tuple[int, ...]
    reason: str = ""


def repair_gstin_ocr(value: object, *, max_changes: int = 2) -> GstinCorrectionSuggestion | None:
    raw = str(value or "")
    original = normalize_gstin(raw)
    if len(original) != 15 or validate_gstin(original).is_valid:
        return None
    chars = list(original)
    changes: list[int] = []
    reasons: list[str] = []
    for index, char in enumerate(chars):
        replacement = None
        if index in _DIGIT_POSITIONS:
            replacement = _DIGIT_FIXES.get(char)
        elif index in _ALPHA_POSITIONS:
            replacement = _ALPHA_FIXES.get(char)
        elif index == 12 and char in {"I", "L"}:
            replacement = "1"
        elif index == 12 and char == "0":
            replacement = "O"
        elif index == 13 and char in {"2", "7"}:
            replacement = "Z"
        if replacement is None or replacement == char:
            continue
        chars[index] = replacement
        changes.append(index)
        reasons.append(f"position {index + 1}: {char} to {replacement}")
        if len(changes) > max_changes:
            return None
    corrected = "".join(chars)
    if not changes or not validate_gstin(corrected).is_valid:
        return None
    return GstinCorrectionSuggestion(raw, original, corrected, tuple(changes), "; ".join(reasons))


def tolerate_gstin(value: object) -> GstinCorrectionSuggestion | None:
    return repair_gstin_ocr(value)
