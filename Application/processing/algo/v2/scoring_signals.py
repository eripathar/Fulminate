from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import List

from rapidfuzz import fuzz

from .defaults import (
    SIG_DATE_ABSENT,
    SIG_DATE_EXACT,
    SIG_DATE_MISMATCH,
    SIG_DATE_PROBABLE,
    SIG_DATE_STRONG,
    SIG_GSTIN_ABSENT,
    SIG_GSTIN_EXACT,
    SIG_GSTIN_MISMATCH,
    SIG_INV_EXACT_CLEANUP,
    SIG_INV_EXACT_NORM,
    SIG_INV_EXACT_RAW,
    SIG_INV_FUZZY,
    SIG_INV_FUZZY_BELOW,
    SIG_INV_NO_MATCH,
    SIG_INV_VALUE_EXACT,
    SIG_INV_VALUE_MISMATCH,
    SIG_INV_VALUE_PROBABLE,
    SIG_INV_VALUE_STRONG,
    SIG_IRN_EXACT,
    SIG_NAME_ABSENT,
    SIG_NAME_EXACT,
    SIG_NAME_HIGH_SIM,
    SIG_NAME_LOW_SIM,
    SIG_NAME_LOW_SIM_BELOW,
    SIG_TAX_ALL_ZERO,
    SIG_TAX_EXACT,
    SIG_TAX_MISMATCH,
    SIG_TAX_PROBABLE,
    SIG_TAX_STRONG,
    SIG_VAL_EXACT,
    SIG_VAL_MISMATCH,
    SIG_VAL_PROBABLE,
    SIG_VAL_STRONG,
)
from .pass1_markers import basic_invoice_text, classify_invoice_marker, invoice_similarity
from .records import RecoConfig, RecoRow, Signal, TraceBuckets, TraceToken
from .matching_cache import feature_for, invoice_value_gap

LIVE_SCORE_WEIGHTS: tuple[tuple[str, float], ...] = (
    (SIG_GSTIN_EXACT, 5.0),
    (SIG_INV_EXACT_RAW, 5.0),
    (SIG_INV_EXACT_NORM, 4.0),
    (SIG_INV_EXACT_CLEANUP, 3.0),
    (SIG_INV_FUZZY, 1.5),
    (SIG_INV_VALUE_EXACT, 1.5),
    (SIG_INV_VALUE_STRONG, 1.0),
    (SIG_INV_VALUE_PROBABLE, 0.5),
    (SIG_VAL_EXACT, 5.0),
    (SIG_VAL_STRONG, 3.0),
    (SIG_VAL_PROBABLE, 1.5),
    (SIG_TAX_EXACT, 5.0),
    (SIG_TAX_STRONG, 2.0),
    (SIG_TAX_PROBABLE, 1.0),
    (SIG_DATE_EXACT, 3.0),
    (SIG_DATE_STRONG, 1.0),
    (SIG_DATE_PROBABLE, 1.0),
    (SIG_NAME_EXACT, 2.0),
    (SIG_NAME_HIGH_SIM, 1.0),
)

_NAME_PUNCT_RE = re.compile(r"[^A-Z0-9]+")
_NAME_TOKEN_MAP = {
    "PVT": "PRIVATE",
    "LTD": "LIMITED",
    "PVTLTD": "PRIVATE LIMITED",
}
_NAME_DROP_TOKENS = {"M/S", "MS"}
_LIGHTWEIGHT_SIGNAL_MODE: ContextVar[bool] = ContextVar("v2_lightweight_signal_mode", default=False)


@dataclass(frozen=True)
class SignalFact:
    """Core score fact retained without Pydantic trace/display overhead."""
    name: str
    weight: float
    detail: str = ""


@contextmanager
def lightweight_signal_mode():
    token = _LIGHTWEIGHT_SIGNAL_MODE.set(True)
    try:
        yield
    finally:
        _LIGHTWEIGHT_SIGNAL_MODE.reset(token)


def make_signal(name: str, weight: float, detail: str = "") -> Signal | SignalFact:
    signal_type = SignalFact if _LIGHTWEIGHT_SIGNAL_MODE.get() else Signal
    return signal_type(name=name, weight=round(weight, 4), detail=detail)


def list_live_score_weights() -> list[tuple[str, float]]:
    return list(LIVE_SCORE_WEIGHTS)


def invoice_signal(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> tuple[Signal, bool]:
    shorter_len = min(len(basic_invoice_text(row_a.invoice_no_raw)), len(basic_invoice_text(row_b.invoice_no_raw)))
    short_guard = shorter_len <= config.short_inv_max_len
    marker, basis = classify_invoice_marker(row_a, row_b, config)
    if basis == "raw":
        return make_signal(SIG_INV_EXACT_RAW, 5.0), short_guard
    if basis == "normalized":
        return make_signal(SIG_INV_EXACT_NORM, 4.0, "punctuation/case normalized"), short_guard
    if basis.startswith("cleanup"):
        return make_signal(SIG_INV_EXACT_CLEANUP, 3.0, basis.replace("cleanup_", "")), short_guard
    if basis == "missing_identifier":
        return make_signal(SIG_INV_NO_MATCH, 0.0, "Invoice number missing"), short_guard
    similarity = invoice_similarity(row_a, row_b)
    if marker == "probable":
        return make_signal(SIG_INV_FUZZY, 1.5, f"{similarity:.0%} similar"), short_guard
    if similarity > 0:
        return make_signal(SIG_INV_FUZZY_BELOW, 0.0, f"{similarity:.0%} similar"), short_guard
    return make_signal(SIG_INV_NO_MATCH, 0.0), short_guard


def invoice_value_signal(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> Signal:
    diff, fallback = invoice_value_gap(row_a, row_b)
    band = band_for_gap(diff, config.inv_value_exact_tol, config.inv_value_strong_tol, config.inv_value_probable_tol)
    basis = "calculated fallback" if fallback else ""
    detail = f"{signed_rupee_gap(diff)}, {basis}" if basis else signed_rupee_gap(diff)
    if band == "exact":
        return make_signal(SIG_INV_VALUE_EXACT, 1.5, basis)
    if band == "strong":
        return make_signal(SIG_INV_VALUE_STRONG, 1.0, detail)
    if band == "probable":
        return make_signal(SIG_INV_VALUE_PROBABLE, 0.5, detail)
    return make_signal(SIG_INV_VALUE_MISMATCH, 0.0, detail)


def taxable_signal(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> Signal:
    feature_a = feature_for(row_a)
    feature_b = feature_for(row_b)
    diff = (feature_a.taxable_value if feature_a else row_a.taxable_value) - (feature_b.taxable_value if feature_b else row_b.taxable_value)
    band = band_for_gap(diff, config.taxable_exact_tol, config.taxable_strong_tol, config.taxable_probable_tol)
    detail = signed_rupee_gap(diff)
    if band == "exact":
        return make_signal(SIG_VAL_EXACT, 5.0)
    if band == "strong":
        return make_signal(SIG_VAL_STRONG, 3.0, detail)
    if band == "probable":
        return make_signal(SIG_VAL_PROBABLE, 1.5, detail)
    return make_signal(SIG_VAL_MISMATCH, 0.0, detail)


def tax_signal(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> Signal:
    feature_a = feature_for(row_a)
    feature_b = feature_for(row_b)
    tax_a = feature_a.total_tax if feature_a else row_a.total_tax
    tax_b = feature_b.total_tax if feature_b else row_b.total_tax
    if tax_a == 0 and tax_b == 0:
        return make_signal(SIG_TAX_ALL_ZERO, 0.0)
    diff = tax_a - tax_b
    band = band_for_gap(diff, config.tax_exact_tol, config.tax_strong_tol, config.tax_probable_tol)
    detail = signed_rupee_gap(diff)
    if band == "exact":
        return make_signal(SIG_TAX_EXACT, 5.0)
    if band == "strong":
        return make_signal(SIG_TAX_STRONG, 2.0, detail)
    if band == "probable":
        return make_signal(SIG_TAX_PROBABLE, 1.0, detail)
    return make_signal(SIG_TAX_MISMATCH, 0.0, detail)


def date_signal(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> Signal:
    feature_a = feature_for(row_a)
    feature_b = feature_for(row_b)
    date_a = feature_a.invoice_date if feature_a else row_a.invoice_date
    date_b = feature_b.invoice_date if feature_b else row_b.invoice_date
    if date_a is None or date_b is None:
        return make_signal(SIG_DATE_ABSENT, 0.0)
    diff_days = (date_a - date_b).days
    detail = signed_day_gap(diff_days)
    band = band_for_gap(float(diff_days), float(config.date_exact_tol_days), float(config.date_strong_tol_days), float(config.date_probable_tol_days))
    if band == "exact":
        return make_signal(SIG_DATE_EXACT, 3.0)
    if band == "strong":
        return make_signal(SIG_DATE_STRONG, 1.0, detail)
    if band == "probable":
        return make_signal(SIG_DATE_PROBABLE, 1.0, detail)
    return make_signal(SIG_DATE_MISMATCH, 0.0, detail)


def name_signal(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> Signal:
    feature_a = feature_for(row_a)
    feature_b = feature_for(row_b)
    name_a = feature_a.supplier_name_upper if feature_a else str(row_a.supplier_name or "").upper().strip()
    name_b = feature_b.supplier_name_upper if feature_b else str(row_b.supplier_name or "").upper().strip()
    if not name_a or not name_b:
        return make_signal(SIG_NAME_ABSENT, 0.0)
    if name_a == name_b:
        return make_signal(SIG_NAME_EXACT, 2.0)
    ratio = name_ratio(
        name_a, name_b,
        normalized_a=feature_a.supplier_name_normalized if feature_a else None,
        normalized_b=feature_b.supplier_name_normalized if feature_b else None,
    )
    detail = f"{ratio:.0%} similar"
    if ratio >= config.name_sim_high:
        return make_signal(SIG_NAME_HIGH_SIM, 1.0, detail)
    if ratio >= config.name_sim_low:
        return make_signal(SIG_NAME_LOW_SIM, 0.0, detail)
    return make_signal(SIG_NAME_LOW_SIM_BELOW, 0.0, detail)


def build_trace_buckets(signals: List[Signal], row_a: RecoRow, row_b: RecoRow) -> TraceBuckets:
    trace_buckets = TraceBuckets()
    for signal in signals:
        token = trace_token_for_signal(signal, row_a, row_b)
        if token is None:
            continue
        if token.bucket == "exact":
            trace_buckets.exact.append(token)
        elif token.bucket == "within_tolerance":
            trace_buckets.within_tolerance.append(token)
        else:
            trace_buckets.beyond_tolerance.append(token)
    return trace_buckets


def trace_token_for_signal(signal: Signal, row_a: RecoRow, row_b: RecoRow) -> TraceToken | None:
    name = signal.name
    if name == SIG_GSTIN_EXACT:
        return make_trace_token("exact", name, "GSTIN")
    if name == SIG_INV_EXACT_RAW:
        return make_trace_token("exact", name, "Inv. No.")
    if name == SIG_INV_EXACT_NORM:
        return make_trace_token("exact", name, "Inv. No.(norm)")
    if name == SIG_INV_EXACT_CLEANUP:
        return make_trace_token("within_tolerance", name, "Inv. No.(cleaned)")
    if name == SIG_INV_VALUE_EXACT:
        text = f"Inv. Val. ({signal.detail})" if signal.detail else "Inv. Val."
        return make_trace_token("exact", name, text)
    if name == SIG_VAL_EXACT:
        return make_trace_token("exact", name, "Taxb. Val.")
    if name == SIG_TAX_EXACT:
        return make_trace_token("exact", name, "Tax")
    if name == SIG_TAX_ALL_ZERO:
        return make_trace_token("exact", name, "Tax(all zero)")
    if name == SIG_DATE_EXACT:
        return make_trace_token("exact", name, "Date")
    if name == SIG_NAME_EXACT:
        return make_trace_token("exact", name, "Name")
    if name == SIG_NAME_HIGH_SIM:
        return make_trace_token("within_tolerance", name, f"Name {percent_text(name_ratio(str(row_a.supplier_name or '').upper().strip(), str(row_b.supplier_name or '').upper().strip()))}")
    if name == SIG_INV_FUZZY:
        return make_trace_token("within_tolerance", name, f"Inv. No.({percent_text(invoice_similarity(row_a, row_b))})")
    if name == SIG_INV_VALUE_STRONG:
        return make_trace_token("within_tolerance", name, f"Inv. Val. ({signal.detail})")
    if name == SIG_INV_VALUE_PROBABLE:
        return make_trace_token("within_tolerance", name, f"Inv. Val. ({signal.detail})", style_key="warning")
    if name == SIG_VAL_STRONG:
        return make_trace_token("within_tolerance", name, f"Taxb. Val. ({signed_rupee_gap(row_a.taxable_value - row_b.taxable_value)})")
    if name == SIG_VAL_PROBABLE:
        return make_trace_token("within_tolerance", name, f"Taxb. Val. ({signed_rupee_gap(row_a.taxable_value - row_b.taxable_value)})", style_key="warning")
    if name == SIG_TAX_STRONG:
        return make_trace_token("within_tolerance", name, f"Tax({signed_rupee_gap(row_a.total_tax - row_b.total_tax)})")
    if name == SIG_TAX_PROBABLE:
        return make_trace_token("within_tolerance", name, f"Tax({signed_rupee_gap(row_a.total_tax - row_b.total_tax)})", style_key="warning")
    if name == SIG_DATE_STRONG:
        return make_trace_token("within_tolerance", name, f"Date({signed_day_gap((row_a.invoice_date - row_b.invoice_date).days)})")
    if name == SIG_DATE_PROBABLE:
        return make_trace_token("within_tolerance", name, f"Date({signed_day_gap((row_a.invoice_date - row_b.invoice_date).days)})", style_key="warning")
    if name == SIG_GSTIN_ABSENT:
        return make_trace_token("beyond_tolerance", name, "GSTIN absent")
    if name == SIG_GSTIN_MISMATCH:
        return make_trace_token("beyond_tolerance", name, f"GSTIN ({row_a.gstin.strip().upper()} vs {row_b.gstin.strip().upper()})", anchor_detail=row_a.gstin, candidate_detail=row_b.gstin)
    if name == SIG_INV_NO_MATCH:
        return make_trace_token("beyond_tolerance", name, signal.detail or "Inv. No. no match")
    if name == SIG_INV_FUZZY_BELOW:
        return make_trace_token("beyond_tolerance", name, f"Inv. No.({percent_text(invoice_similarity(row_a, row_b))})")
    if name == SIG_INV_VALUE_MISMATCH:
        return make_trace_token("beyond_tolerance", name, f"Inv. Val. ({signal.detail})")
    if name == SIG_VAL_MISMATCH:
        return make_trace_token("beyond_tolerance", name, f"Taxb. Val. ({signed_rupee_gap(row_a.taxable_value - row_b.taxable_value)})")
    if name == SIG_TAX_MISMATCH:
        return make_trace_token("beyond_tolerance", name, f"Tax({signed_rupee_gap(row_a.total_tax - row_b.total_tax)})")
    if name == SIG_DATE_ABSENT:
        return make_trace_token("beyond_tolerance", name, "Date absent")
    if name == SIG_DATE_MISMATCH:
        return make_trace_token("beyond_tolerance", name, f"Date({signed_day_gap((row_a.invoice_date - row_b.invoice_date).days)})")
    if name == SIG_NAME_ABSENT:
        return make_trace_token("beyond_tolerance", name, "Name absent")
    if name in {SIG_NAME_LOW_SIM, SIG_NAME_LOW_SIM_BELOW}:
        return make_trace_token("beyond_tolerance", name, f"Name {percent_text(name_ratio(str(row_a.supplier_name or '').upper().strip(), str(row_b.supplier_name or '').upper().strip()))}", style_key="warning")
    return None


def band_for_gap(diff: float, exact_tol: float, strong_tol: float, probable_tol: float) -> str:
    abs_diff = abs(diff)
    if abs_diff <= exact_tol:
        return "exact"
    if abs_diff <= strong_tol:
        return "strong"
    if abs_diff <= probable_tol:
        return "probable"
    return "mismatch"


def make_trace_token(
    bucket: str,
    code: str,
    display_text: str,
    *,
    anchor_detail: str = "",
    candidate_detail: str = "",
    style_key: str = "normal",
) -> TraceToken:
    return TraceToken(bucket=bucket, code=code, display_text=display_text, anchor_detail=anchor_detail, candidate_detail=candidate_detail, style_key=style_key)


def name_ratio(name_a: str, name_b: str, *, normalized_a: str | None = None, normalized_b: str | None = None) -> float:
    normalized_a = normalize_supplier_name(name_a) if normalized_a is None else normalized_a
    normalized_b = normalize_supplier_name(name_b) if normalized_b is None else normalized_b
    if normalized_a and normalized_b and normalized_a.replace(" ", "") == normalized_b.replace(" ", ""):
        return 1.0
    return fuzz.token_set_ratio(name_a, name_b) / 100.0


def _normalize_name_for_similarity(value: str) -> str:
    text = str(value or "").upper().strip().replace("&", " AND ")
    tokens = [token for token in _NAME_PUNCT_RE.sub(" ", text).split() if token]
    normalized_tokens: list[str] = []
    for token in tokens:
        if token in _NAME_DROP_TOKENS:
            continue
        normalized_tokens.append(_NAME_TOKEN_MAP.get(token, token))
    return " ".join(normalized_tokens)


def normalize_supplier_name(value: object) -> str:
    """Return the supplier-name form used by the existing similarity signal."""
    return _normalize_name_for_similarity(str(value or ""))


def percent_text(value: float) -> str:
    return f"{max(0.0, min(1.0, value)):.0%}"


def signed_day_gap(days: int) -> str:
    return f"{days:+d}d"


def signed_rupee_gap(amount: float) -> str:
    rounded = round(float(amount or 0.0), 2)
    if rounded == 0:
        return "₹0"
    sign = "+" if rounded > 0 else "-"
    absolute = abs(rounded)
    whole = int(absolute)
    fraction = int(round((absolute - whole) * 100))
    if not fraction:
        return f"{sign}₹{whole}"
    return f"{sign}₹{whole}.{fraction:02d}"


__all__ = [
    "SIG_IRN_EXACT",
    "SignalFact",
    "band_for_gap",
    "build_trace_buckets",
    "date_signal",
    "invoice_signal",
    "invoice_value_signal",
    "list_live_score_weights",
    "make_signal",
    "lightweight_signal_mode",
    "name_ratio",
    "normalize_supplier_name",
    "name_signal",
    "signed_day_gap",
    "signed_rupee_gap",
    "tax_signal",
    "taxable_signal",
]
