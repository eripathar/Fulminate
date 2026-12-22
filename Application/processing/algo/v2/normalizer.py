"""Invoice identity helpers shared by loaders and the v2 reco engine."""

from __future__ import annotations

import re
from datetime import date, datetime
from math import isnan
from typing import Any, Tuple

_PUNCT_RE = re.compile(r"[\-\/\.\s\_,;:#@]")
_TOKEN_SPLIT_RE = re.compile(r"[\-\/\.\s\_,;:#@]+")
_FY_SHORT_YEAR_MIN = 17
_FY_SHORT_YEAR_MAX = 30
_FY_FULL_YEAR_MIN = 2017
_FY_FULL_YEAR_MAX = 2030
_EXCEL_ERROR_VALUES = frozenset({
    "#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA", "#SPILL!", "#CALC!",
})


def _is_short_year(token: str) -> bool:
    return len(token) == 2 and token.isdigit() and _FY_SHORT_YEAR_MIN <= int(token) <= _FY_SHORT_YEAR_MAX


def _is_full_year(token: str) -> bool:
    return len(token) == 4 and token.isdigit() and _FY_FULL_YEAR_MIN <= int(token) <= _FY_FULL_YEAR_MAX


def _is_concat_short_fy(token: str) -> bool:
    if len(token) != 4 or not token.isdigit():
        return False
    left = int(token[:2])
    right = int(token[2:])
    return _FY_SHORT_YEAR_MIN <= left <= _FY_SHORT_YEAR_MAX and right == ((left + 1) % 100)


def _is_concat_full_fy(token: str) -> bool:
    if len(token) != 8 or not token.isdigit():
        return False
    left = int(token[:4])
    right = int(token[4:])
    return _FY_FULL_YEAR_MIN <= left <= _FY_FULL_YEAR_MAX and right == left + 1


def _is_fy_prefixed_token(token: str) -> bool:
    if token == "FY":
        return True
    for prefix in ("FY", "F"):
        if not token.startswith(prefix):
            continue
        suffix = token[len(prefix):]
        if not suffix:
            return True
        return _is_short_year(suffix) or _is_full_year(suffix) or _is_concat_short_fy(suffix) or _is_concat_full_fy(suffix)
    return False


def _is_year_like_token(token: str) -> bool:
    return (
        _is_short_year(token)
        or _is_full_year(token)
        or _is_concat_short_fy(token)
        or _is_concat_full_fy(token)
        or _is_fy_prefixed_token(token)
    )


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


def _drop_fy_tokens(text: str) -> str:
    tokens = [token for token in _TOKEN_SPLIT_RE.split(text) if token]
    if not tokens:
        return text
    drop_indexes: set[int] = set()
    for index, token in enumerate(tokens):
        if _is_concat_short_fy(token) or _is_concat_full_fy(token) or _is_full_year(token) or _is_fy_prefixed_token(token):
            drop_indexes.add(index)
            continue
        if not _is_short_year(token):
            continue
        prev_token = tokens[index - 1] if index > 0 else ""
        next_token = tokens[index + 1] if index + 1 < len(tokens) else ""
        if (
            _is_fy_prefixed_token(prev_token)
            or _is_fy_prefixed_token(next_token)
            or _is_adjacent_year_pair(prev_token, token)
            or _is_adjacent_year_pair(token, next_token)
            or (_is_short_year(prev_token) and _is_short_year(next_token))
        ):
            drop_indexes.add(index)
    return "".join(token for index, token in enumerate(tokens) if index not in drop_indexes)


def derive_supply_type(igst: float, cgst: float, sgst: float) -> str:
    if igst > 0:
        return "interstate"
    if cgst > 0 or sgst > 0:
        return "intrastate"
    return "unknown"


def invoice_identifier_text(value: object) -> str:
    if value is None or (isinstance(value, float) and isnan(value)):
        return ""
    text = str(value).strip()
    return "" if text.upper() in _EXCEL_ERROR_VALUES or _TOKEN_SPLIT_RE.fullmatch(text) else text


def normalize_invoice_no(
    raw_value: Any,
    *,
    strip_leading_zeros: bool = True,
    strip_fy_suffix: bool = True,
) -> Tuple[str, bool]:
    was_date_artifact = isinstance(raw_value, (date, datetime))
    text = invoice_identifier_text(raw_value)
    if not text:
        return "", was_date_artifact
    if strip_fy_suffix and text and not was_date_artifact:
        text = _drop_fy_tokens(text.upper())
    else:
        text = text.upper()
    text = _PUNCT_RE.sub("", text)
    if strip_leading_zeros:
        text = text.lstrip("0") or "0"
    return text, was_date_artifact
