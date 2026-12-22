"""Compact reconciliation review decision helpers."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def selection_policy(review_state: Mapping[str, object], name: str) -> dict[str, Any] | None:
    value = review_state.get(f"{name}_selection")
    return dict(value) if isinstance(value, Mapping) else None


def selection_contains(
    policy: Mapping[str, object] | None,
    key: object,
    row: Mapping[str, object] | None = None,
) -> bool:
    if not policy:
        return False
    text = str(key)
    mode = str(policy.get("mode") or "none").strip().lower()
    include = {str(value) for value in _values(policy.get("include"))}
    exclude = {str(value) for value in _values(policy.get("exclude"))}
    selected = mode == "all"
    if mode == "predicate":
        predicate = str(policy.get("predicate") or "")
        selected = predicate in {str(value) for value in _values((row or {}).get("quick_select_modes"))}
    if text in include:
        selected = True
    if text in exclude:
        selected = False
    return selected


def resolve_selected_values(
    rows: Iterable[Mapping[str, object]],
    *,
    key: str,
    policy: Mapping[str, object] | None,
    legacy: Iterable[object] = (),
) -> Iterable[object]:
    if policy is None:
        yield from legacy
        return
    for row in rows:
        value = row.get(key)
        if value is not None and selection_contains(policy, value, row):
            yield value


def tax_basis_value(review_state: Mapping[str, object], row_id: object) -> str:
    overrides = dict(review_state.get("tax_basis_overrides") or {})
    value = overrides.get(str(row_id), review_state.get("tax_basis_default", ""))
    normalized = str(value or "").strip().lower()
    return normalized if normalized in {"tax_heads", "total_tax"} else ""


def tax_basis_selections(review_state: Mapping[str, object]) -> dict[str, object]:
    selected = dict(review_state.get("tax_basis_selections") or {})
    default = str(review_state.get("tax_basis_default") or "").strip().lower()
    if default in {"tax_heads", "total_tax"}:
        selected["__default__"] = default
    selected.update(dict(review_state.get("tax_basis_overrides") or {}))
    return selected


def _values(value: object) -> list[object]:
    return list(value) if isinstance(value, (list, tuple, set, frozenset)) else []


__all__ = [
    "resolve_selected_values",
    "selection_contains",
    "selection_policy",
    "tax_basis_selections",
    "tax_basis_value",
]
