"""Reusable selection of zero-only export rows and optional numeric columns."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation


def is_zero_or_blank(value: object) -> bool:
    if value is None or value == "":
        return True
    try:
        return Decimal(str(value)) == 0
    except (InvalidOperation, ValueError):
        return False


def select_zero_rows(rows: list[dict], measures: tuple[str, ...], mode: str) -> tuple[list[dict], list[int]]:
    zero_indexes = [index for index, row in enumerate(rows) if all(is_zero_or_blank(row.get(key)) for key in measures)]
    if mode == "omit":
        excluded = set(zero_indexes)
        return [row for index, row in enumerate(rows) if index not in excluded], []
    return rows, zero_indexes if mode == "hide" else []


def zero_columns(rows: list[dict], columns: tuple[str, ...], mode: str) -> set[str]:
    if mode not in {"hide", "omit"} or not rows:
        return set()
    return {name for name in columns if all(is_zero_or_blank(row.get(name)) for row in rows)}
