"""Invoice serial-number sequence analysis for the standalone RCM tool."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import Enum
import re
from typing import Sequence


class SerialIssueType(str, Enum):
    MISSING_NUMBER = "MISSING_NUMBER"
    DUPLICATE_NUMBER = "DUPLICATE_NUMBER"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    DESCENDING = "DESCENDING"
    INCONSISTENT_PADDING = "INCONSISTENT_PADDING"
    AMBIGUOUS_SERIAL = "AMBIGUOUS_SERIAL"
    PATTERN_CHANGE = "PATTERN_CHANGE"


@dataclass(frozen=True)
class SerialIssue:
    issue_type: SerialIssueType
    invoice_number: str
    source_position: int | None
    pattern: str
    message: str


@dataclass(frozen=True)
class _Tokenized:
    value: str
    position: int
    tokens: tuple[str, ...]
    numeric_indexes: tuple[int, ...]
    pattern: str


def _tokenize(value: str, position: int) -> _Tokenized:
    tokens = tuple(part for part in re.split(r"(\d+)", value.strip()) if part != "")
    numeric_indexes = tuple(index for index, token in enumerate(tokens) if token.isdigit())
    pattern = "".join(
        "{N}" if token.isdigit() else re.sub(r"\s+", "", token).upper()
        for token in tokens
    )
    return _Tokenized(value, position, tokens, numeric_indexes, pattern)


def _serial_candidates(rows: list[_Tokenized]) -> list[int]:
    if not rows:
        return []
    candidates: list[int] = []
    for token_index in rows[0].numeric_indexes:
        values = [int(row.tokens[token_index]) for row in rows]
        if len(set(values)) > 1:
            candidates.append(token_index)
    if len(candidates) <= 1:
        return candidates
    non_year = [
        index for index in candidates
        if not all(1900 <= int(row.tokens[index]) <= 2200 for row in rows)
    ]
    return non_year or candidates


def _issue(
    kind: SerialIssueType,
    row: _Tokenized | None,
    pattern: str,
    message: str,
) -> SerialIssue:
    return SerialIssue(
        kind,
        row.value if row else "",
        row.position if row else None,
        pattern,
        message,
    )


def check_invoice_sequence(invoice_numbers: Sequence[str]) -> list[SerialIssue]:
    """Return non-blocking sequence findings for invoice numbers in source order."""
    tokenized = [
        _tokenize(str(value or "").strip(), position)
        for position, value in enumerate(invoice_numbers, start=1)
        if str(value or "").strip()
    ]
    groups: dict[str, list[_Tokenized]] = defaultdict(list)
    for row in tokenized:
        groups[row.pattern].append(row)

    issues: list[SerialIssue] = []
    if len(groups) > 1:
        pattern_counts = Counter(row.pattern for row in tokenized)
        dominant, dominant_count = pattern_counts.most_common(1)[0]
        for row in tokenized:
            if row.pattern != dominant and pattern_counts[row.pattern] <= max(1, dominant_count // 4):
                issues.append(_issue(
                    SerialIssueType.PATTERN_CHANGE,
                    row,
                    row.pattern,
                    "Invoice number uses an unexpected structural pattern.",
                ))

    for pattern, rows in groups.items():
        if len(rows) < 2:
            continue
        exact_counts = Counter(row.value for row in rows)
        if len(exact_counts) == 1:
            issues.append(_issue(
                SerialIssueType.DUPLICATE_NUMBER,
                rows[0],
                pattern,
                f"Invoice number appears {len(rows)} times.",
            ))
            continue
        candidates = _serial_candidates(rows)
        if len(candidates) != 1:
            issues.append(_issue(
                SerialIssueType.AMBIGUOUS_SERIAL,
                rows[0],
                pattern,
                "Serial component could not be inferred uniquely.",
            ))
            continue

        index = candidates[0]
        serials = [int(row.tokens[index]) for row in rows]
        widths = [len(row.tokens[index]) for row in rows]
        if len(set(widths)) > 1:
            issues.append(_issue(
                SerialIssueType.INCONSISTENT_PADDING,
                rows[0],
                pattern,
                "Serial number padding is inconsistent within this invoice pattern.",
            ))

        counts = Counter(serials)
        for serial, count in counts.items():
            if count > 1:
                first = rows[serials.index(serial)]
                issues.append(_issue(
                    SerialIssueType.DUPLICATE_NUMBER,
                    first,
                    pattern,
                    f"Serial number {serial} appears {count} times.",
                ))

        unique = sorted(set(serials))
        if unique:
            missing = [number for number in range(unique[0], unique[-1] + 1) if number not in counts]
            if missing:
                preview = ", ".join(str(value).zfill(max(widths)) for value in missing[:20])
                suffix = " ..." if len(missing) > 20 else ""
                issues.append(_issue(
                    SerialIssueType.MISSING_NUMBER,
                    rows[0],
                    pattern,
                    f"Missing serial number(s): {preview}{suffix}",
                ))

        if len(serials) >= 2:
            descending_steps = sum(
                current < previous for previous, current in zip(serials, serials[1:])
            )
            if descending_steps == len(serials) - 1:
                issues.append(_issue(
                    SerialIssueType.DESCENDING,
                    rows[0],
                    pattern,
                    "Invoice serials are in descending source order.",
                ))
            elif serials != sorted(serials):
                offending_index = next(
                    index for index in range(1, len(serials))
                    if serials[index] < serials[index - 1]
                )
                issues.append(_issue(
                    SerialIssueType.OUT_OF_ORDER,
                    rows[offending_index],
                    pattern,
                    "Invoice serial is out of ascending source order.",
                ))
    return issues


__all__ = ["SerialIssue", "SerialIssueType", "check_invoice_sequence"]
