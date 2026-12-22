from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product

from .gstin_validation import (
    GSTIN_CHARS,
    VALID_PAN_ENTITY_CODES,
    VALID_STATE_CODES,
    compute_mod36_checksum,
    normalize_gstin,
    validate_gstin,
    validate_pan,
)

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGITS = "0123456789"
REGISTRATION_CHARS = "123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
RECOVERABLE_POSITIONS = tuple(range(13))
AUTOMATIC_RECOVERY_POSITIONS = tuple(range(14))
OCR_ALTERNATIVES = {
    "0": "O", "O": "0", "1": "IL", "I": "1", "L": "1", "2": "Z", "Z": "2",
    "5": "S", "S": "5", "8": "B", "B": "8", "<": "K",
}


@dataclass(frozen=True)
class GstinRecoveryCandidate:
    gstin: str
    changes: tuple[int, ...]
    score: int
    reason: str


@dataclass(frozen=True)
class GstinRecoveryResult:
    original: str
    pattern: str
    selected_positions: tuple[int, ...]
    suggested_positions: tuple[int, ...]
    candidates: tuple[GstinRecoveryCandidate, ...]
    pan: str | None
    pan_valid: bool
    truncated: bool


def allowed_characters(position: int) -> str:
    if position in {0, 1, 7, 8, 9, 10}:
        return DIGITS
    if position == 5:
        return "".join(sorted(VALID_PAN_ENTITY_CODES))
    if position in {2, 3, 4, 6, 11}:
        return LETTERS
    if position == 12:
        return REGISTRATION_CHARS
    if position == 13:
        return "Z"
    if position == 14:
        return GSTIN_CHARS
    return ""


def suggest_recovery_positions(value: object) -> tuple[int, ...]:
    original = normalize_gstin(value)
    if len(original) != 15:
        return ()
    result = validate_gstin(original)
    positions = [
        issue.position for issue in result.issues
        if issue.position is not None and issue.position in RECOVERABLE_POSITIONS
    ]
    if positions:
        return tuple(dict.fromkeys(positions))[:2]
    if any(issue.code == "CHECKSUM_MISMATCH" for issue in result.issues):
        likely = [index for index in RECOVERABLE_POSITIONS if original[index] in OCR_ALTERNATIVES]
        return tuple(likely[:2] or (12,))
    return ()


def _candidate_score(original: str, candidate: str, changes: tuple[int, ...]) -> int:
    score = 100 - len(changes) * 20
    for index in changes:
        replacement = candidate[index]
        if replacement in OCR_ALTERNATIVES.get(original[index], ""):
            score += 18
        if index < 2 and candidate[:2] == original[:2]:
            score += 8
        if index == 12 and candidate[12] == original[12]:
            score += 4
    return score


def _recovery_reason(original: str, changes: tuple[int, ...]) -> str:
    if changes == (13,):
        return "Character 14 changed to the required Z; original checksum confirms it"
    if len(changes) == 1:
        return f"Character {changes[0] + 1} corrected; original checksum confirms it"
    return "Two characters corrected and original checksum confirms them"


def recover_gstin_candidates(
    value: object,
    *,
    positions: list[int] | tuple[int, ...] | None = None,
    wildcard_count: int = 1,
    max_candidates: int = 20,
    unrestricted: bool = False,
) -> GstinRecoveryResult:
    original = normalize_gstin(value)
    suggested = suggest_recovery_positions(original)
    if wildcard_count not in {1, 2}:
        raise ValueError("Recovery supports one or two uncertain positions")
    if len(original) in {13, 14}:
        return _recover_missing_characters(
            original,
            wildcard_count=wildcard_count,
            max_candidates=max_candidates,
        )
    if len(original) != 15:
        return GstinRecoveryResult(original, original, (), suggested, (), None, False, False)

    validation = validate_gstin(original)
    automatic_scan = wildcard_count == 1 and not positions
    automatic_positions = AUTOMATIC_RECOVERY_POSITIONS if unrestricted or automatic_scan else suggested
    selected = tuple(dict.fromkeys(int(position) for position in (positions or automatic_positions)))
    allowed_positions = AUTOMATIC_RECOVERY_POSITIONS if not positions else RECOVERABLE_POSITIONS
    if any(position not in allowed_positions for position in selected):
        raise ValueError("Only positions 1-13 can be uncertain; position 14 is fixed Z and 15 is calculated")
    if len(selected) < wildcard_count:
        raise ValueError(f"Select at least {wildcard_count} uncertain position(s)")

    groups = list(combinations(selected, wildcard_count))
    ranked: dict[str, GstinRecoveryCandidate] = {}
    generated_valid = 0
    for group in groups:
        choices: list[str] = []
        for position in group:
            if unrestricted or automatic_scan:
                choices.append(allowed_characters(position))
            else:
                alternatives = OCR_ALTERNATIVES.get(original[position], "")
                choices.append("".join(char for char in alternatives if char in allowed_characters(position)))
        if any(not choice for choice in choices):
            continue
        for replacements in product(*choices):
            chars = list(original)
            for position, replacement in zip(group, replacements):
                chars[position] = replacement
            body = "".join(chars[:14])
            if body[:2] not in VALID_STATE_CODES or not validate_pan(body[2:12]).is_valid:
                continue
            candidate = "".join(chars)
            if candidate == original or not validate_gstin(candidate).is_valid:
                continue
            generated_valid += 1
            changes = tuple(index for index, (left, right) in enumerate(zip(original, candidate)) if left != right)
            item = GstinRecoveryCandidate(
                candidate, changes, _candidate_score(original, candidate, changes),
                _recovery_reason(original, changes),
            )
            current = ranked.get(candidate)
            if current is None or item.score > current.score:
                ranked[candidate] = item

    if wildcard_count == 1 and validation.checksum_expected:
        corrected = original[:14] + validation.checksum_expected
        if corrected != original and validate_gstin(corrected).is_valid:
            ranked[corrected] = GstinRecoveryCandidate(
                corrected,
                (14,),
                90,
                "Checksum correction: only character 15 was recalculated",
            )
    candidates = tuple(sorted(ranked.values(), key=lambda item: (-item.score, item.gstin))[:max_candidates])
    pattern_positions = groups[0] if len(groups) == 1 else selected
    if len(candidates) == 1 and candidates[0].changes == (14,):
        pattern = original[:14] + "?"
    else:
        pattern = "".join("?" if index in pattern_positions else char for index, char in enumerate(original))
    pan = original[2:12]
    return GstinRecoveryResult(
        original, pattern, selected, suggested, candidates,
        pan if validate_pan(pan).is_valid else None, validate_pan(pan).is_valid,
        generated_valid > max_candidates,
    )


def _recover_missing_characters(
    original: str,
    *,
    wildcard_count: int,
    max_candidates: int,
) -> GstinRecoveryResult:
    missing_count = 15 - len(original)
    if wildcard_count != missing_count:
        raise ValueError(f"This input is missing {missing_count} character(s); choose {missing_count}-character recovery")
    ranked: dict[str, GstinRecoveryCandidate] = {}
    generated_valid = 0
    for missing_positions in combinations(range(15), missing_count):
        fixed_positions = [position for position in range(15) if position not in missing_positions]
        template = [""] * 15
        for position, char in zip(fixed_positions, original):
            template[position] = char
        choices = [allowed_characters(position) for position in missing_positions if position != 14]
        for replacements in product(*choices) if choices else [()]:
            chars = list(template)
            replacement_index = 0
            for position in missing_positions:
                if position == 14:
                    continue
                chars[position] = replacements[replacement_index]
                replacement_index += 1
            if chars[13] != "Z":
                continue
            body = "".join(chars[:14])
            if len(body) != 14 or body[:2] not in VALID_STATE_CODES or not validate_pan(body[2:12]).is_valid:
                continue
            expected = compute_mod36_checksum(body)
            if 14 in missing_positions:
                chars[14] = expected
            elif chars[14] != expected:
                continue
            candidate = "".join(chars)
            if not validate_gstin(candidate).is_valid:
                continue
            generated_valid += 1
            score = 110 - missing_count * 15
            item = GstinRecoveryCandidate(
                candidate,
                tuple(missing_positions),
                score,
                f"Inserted {missing_count} missing character(s); checksum validated locally",
            )
            ranked[candidate] = item
    candidates = tuple(sorted(ranked.values(), key=lambda item: (-item.score, item.gstin))[:max_candidates])
    pattern = candidates[0].gstin if len(candidates) == 1 else original
    pan = candidates[0].gstin[2:12] if candidates else None
    return GstinRecoveryResult(
        original,
        pattern,
        (),
        (),
        candidates,
        pan,
        bool(pan and validate_pan(pan).is_valid),
        generated_valid > max_candidates,
    )
