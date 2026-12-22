from __future__ import annotations

from Application.processing.algo.v2.records import TraceBuckets

TRACE_COLUMN_EXACT = "exact matches"
TRACE_COLUMN_WITHIN_TOL = "within tolerance"
TRACE_COLUMN_BEYOND_TOL = "beyond tolerance"

DISPLAY_TIER_EXACT = "Exact"
DISPLAY_TIER_STRONG = "Strong"
DISPLAY_TIER_PROBABLE = "Probable"
DISPLAY_TIER_MISMATCH = "Mismatch"
DISPLAY_TIER_BOOKS_ONLY = "in books, not in 2B"
DISPLAY_TIER_TWO_B_ONLY = "in 2B, not in books"

DISPLAY_TIER_ORDER = (
    DISPLAY_TIER_EXACT,
    DISPLAY_TIER_STRONG,
    DISPLAY_TIER_PROBABLE,
    DISPLAY_TIER_MISMATCH,
    DISPLAY_TIER_BOOKS_ONLY,
    DISPLAY_TIER_TWO_B_ONLY,
)

_SPECIAL_DISPLAY_TIER_MAP = {
    "In Books, Not in 2B": DISPLAY_TIER_BOOKS_ONLY,
    "In 2B, Not in Books": DISPLAY_TIER_TWO_B_ONLY,
}


def render_trace_columns(trace_buckets: TraceBuckets) -> tuple[str, str, str]:
    return (
        _render_bucket(trace_buckets.exact),
        _render_bucket(trace_buckets.within_tolerance),
        _render_bucket(trace_buckets.beyond_tolerance),
    )


def resolve_display_tier(value: str) -> str:
    value = str(value or "").strip()
    if value in _SPECIAL_DISPLAY_TIER_MAP:
        return _SPECIAL_DISPLAY_TIER_MAP[value]
    return value


def _render_bucket(tokens) -> str:
    parts = [str(token.display_text).strip() for token in tokens if str(token.display_text).strip()]
    return " | ".join(parts)
