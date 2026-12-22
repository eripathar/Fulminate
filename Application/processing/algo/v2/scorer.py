"""Pure pair scoring and trace encoding for the v2 reco engine."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import List

from .defaults import (
    SIG_GSTIN_ABSENT,
    SIG_GSTIN_EXACT,
    SIG_GSTIN_MISMATCH,
    SIG_IRN_EXACT,
    TIER_EXACT,
    TIER_MISMATCH,
    TIER_PROBABLE,
    TIER_STRONG,
    TRACE_FIELD_SEPARATOR,
    TRACE_SEPARATOR,
)
from .pass1_markers import MARKER_MISMATCH, MARKER_PROBABLE, build_first_pass_markers
from .records import MatchScore, RecoConfig, RecoRow, Signal, TraceBuckets
from .tier_caps import cap_amount_tier

INVALID_SUPPLIER_GSTIN_CAP = "invalid_supplier_gstin"
from .scoring_signals import (
    build_trace_buckets,
    date_signal,
    invoice_signal,
    invoice_value_signal,
    make_signal,
    name_signal,
    tax_signal,
    taxable_signal,
    SignalFact,
    lightweight_signal_mode,
)


@dataclass(frozen=True)
class PairDecision:
    """All non-display state needed by Stage B and cascade resolution."""
    total: float
    tier: str
    signal_facts: tuple[SignalFact, ...]
    tier_cap_reasons: tuple[str, ...] = ()
    first_pass_band: str = ""
    invoice_marker_band: str = ""
    invoice_match_basis: str = ""
    inv_value_marker_band: str = ""
    taxable_marker_band: str = ""
    tax_marker_band: str = ""
    date_marker_band: str = ""


def decision_with_resolution_state(decision: PairDecision, *, tier: str, reasons: list[str] | None = None) -> PairDecision:
    merged_reasons = tuple(dict.fromkeys([*decision.tier_cap_reasons, *(reasons or [])]))
    if "tax_diff_beyond_cutoff" in merged_reasons:
        tier = TIER_MISMATCH
    if INVALID_SUPPLIER_GSTIN_CAP in merged_reasons and tier in {TIER_EXACT, TIER_STRONG}:
        tier = TIER_PROBABLE
    return replace(decision, tier=tier, tier_cap_reasons=merged_reasons)


def encode_match_trace(signals: List[Signal]) -> str:
    parts = []
    for signal in signals:
        detail = signal.detail.replace(TRACE_SEPARATOR, "/").replace(TRACE_FIELD_SEPARATOR, ";")
        parts.append(f"{signal.name}:{signal.weight:g}:{detail}")
    return TRACE_SEPARATOR.join(parts)


def _humanize_trace(signals: List[Signal]) -> str:
    pieces = []
    for signal in signals:
        label = signal.name.replace("_", " ").title()
        suffix = f" ({signal.detail})" if signal.detail else ""
        pieces.append(f"{label} {signal.weight:+g}{suffix}")
    return "; ".join(pieces)


def score_pair(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> MatchScore:
    return materialize_pair_decision(build_pair_decision(row_a, row_b, config), row_a, row_b)


def build_pair_decision(row_a: RecoRow, row_b: RecoRow, config: RecoConfig) -> PairDecision:
    if row_a.irn and row_b.irn and row_a.irn == row_b.irn:
        return _build_pair_decision(
            total=99.0, signals=(SignalFact(SIG_IRN_EXACT, 99.0, "IRN cryptographic match"),),
            tier=TIER_EXACT, row_a=row_a, row_b=row_b, config=config,
            short_guard=False, short_invoice_supported=True,
        )

    with lightweight_signal_mode():
        signals: list[SignalFact] = []
        gstin_a = str(row_a.gstin or "").strip().upper()
        gstin_b = str(row_b.gstin or "").strip().upper()
        if not gstin_a or not gstin_b:
            signals.append(make_signal(SIG_GSTIN_ABSENT, 0.0, "GSTIN not available in one or both rows"))
        elif gstin_a == gstin_b:
            signals.append(make_signal(SIG_GSTIN_EXACT, 5.0))
        else:
            signals.append(make_signal(SIG_GSTIN_MISMATCH, 0.0, f"{gstin_a} vs {gstin_b}"))
        inv_signal, short_guard = invoice_signal(row_a, row_b, config)
        signals.extend((inv_signal, invoice_value_signal(row_a, row_b, config), taxable_signal(row_a, row_b, config), tax_signal(row_a, row_b, config), date_signal(row_a, row_b, config), name_signal(row_a, row_b, config)))

    total = round(sum(signal.weight for signal in signals), 4)
    short_invoice_supported = _short_invoice_has_support(signals)
    tier, reasons = _base_tier(total, config, short_guard, short_invoice_supported)
    return _build_pair_decision(
        total=total, signals=tuple(signals), tier=tier, row_a=row_a, row_b=row_b, config=config,
        short_guard=short_guard, short_invoice_supported=short_invoice_supported, reasons=reasons,
    )


def _build_pair_decision(
    *,
    total: float,
    signals: tuple[SignalFact, ...],
    tier: str,
    row_a: RecoRow,
    row_b: RecoRow,
    config: RecoConfig,
    short_guard: bool,
    short_invoice_supported: bool,
    reasons: list[str] | None = None,
) -> PairDecision:
    first_pass_markers = build_first_pass_markers(row_a, row_b, config)
    tier_cap_reasons = list(reasons or [])
    if config.tax_head_mismatch_cutoff is None:
        # Without a configured tax cutoff, the combined-tax band is the only amount limit. Other amounts only affect the score.
        tier, tax_reasons = cap_amount_tier(tier, first_pass_markers["tax_marker"])
        tier_cap_reasons.extend(tax_reasons)
    elif first_pass_markers["tax_marker"] in {MARKER_PROBABLE, MARKER_MISMATCH}:
        # A tax gap within the cutoff still needs checking, and Probable keeps Suggested 3B on the lower tax.
        tier, tax_reasons = cap_amount_tier(tier, MARKER_PROBABLE)
        tier_cap_reasons.extend(tax_reasons)
    if row_a.unresolved_supplier_gstin or row_b.unresolved_supplier_gstin:
        tier_cap_reasons.append(INVALID_SUPPLIER_GSTIN_CAP)
        if tier in {TIER_EXACT, TIER_STRONG}:
            tier = TIER_PROBABLE
    if config.tax_head_mismatch_cutoff is not None:
        gaps = [abs(row_a.total_tax - row_b.total_tax)] if row_a.combined_tax_override is not None or row_b.combined_tax_override is not None else [abs(getattr(row_a, head) - getattr(row_b, head)) for head in ("igst", "cgst", "sgst", "cess")]
        if max(gaps) > config.tax_head_mismatch_cutoff:
            tier = TIER_MISMATCH
            tier_cap_reasons.append("tax_diff_beyond_cutoff")
    if short_guard and not short_invoice_supported and "short_invoice_support_missing" not in tier_cap_reasons:
        tier_cap_reasons.append("short_invoice_support_missing")
    return PairDecision(
        total=total,
        tier=tier,
        signal_facts=signals,
        tier_cap_reasons=tier_cap_reasons,
        first_pass_band=first_pass_markers["first_pass_band"],
        invoice_marker_band=first_pass_markers["invoice_marker"],
        invoice_match_basis=first_pass_markers["invoice_match_basis"],
        inv_value_marker_band=first_pass_markers["inv_value_marker"],
        taxable_marker_band=first_pass_markers["taxable_marker"],
        tax_marker_band=first_pass_markers["tax_marker"],
        date_marker_band=first_pass_markers["date_marker"],
    )


def materialize_pair_decision(decision: PairDecision, row_a: RecoRow, row_b: RecoRow) -> MatchScore:
    signals = [Signal(name=fact.name, weight=fact.weight, detail=fact.detail) for fact in decision.signal_facts]
    return MatchScore(
        total=decision.total, signals=signals, tier=decision.tier,
        trace_buckets=build_trace_buckets(signals, row_a, row_b),
        tier_cap_reasons=list(decision.tier_cap_reasons),
        match_trace=encode_match_trace(signals), match_trace_text=_humanize_trace(signals),
        first_pass_band=decision.first_pass_band, invoice_marker_band=decision.invoice_marker_band,
        invoice_match_basis=decision.invoice_match_basis, inv_value_marker_band=decision.inv_value_marker_band,
        taxable_marker_band=decision.taxable_marker_band, tax_marker_band=decision.tax_marker_band,
        date_marker_band=decision.date_marker_band,
    )


def _base_tier(total: float, config: RecoConfig, short_guard: bool, short_invoice_supported: bool) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if short_guard and not short_invoice_supported:
        return TIER_MISMATCH, ["short_invoice_support_missing"]
    if total >= config.exact_score:
        return TIER_EXACT, reasons
    if total >= config.strong_score:
        return TIER_STRONG, reasons
    if total >= config.probable_score:
        return TIER_PROBABLE, reasons
    return TIER_MISMATCH, reasons


def _short_invoice_has_support(signals: List[Signal] | list[SignalFact]) -> bool:
    return any(signal.name == SIG_GSTIN_EXACT and signal.weight > 0 for signal in signals) or any(
        signal.name in {
            "INV_VALUE_EXACT",
            "INV_VALUE_STRONG",
            "INV_VALUE_PROBABLE",
            "VAL_EXACT",
            "VAL_STRONG",
            "VAL_PROBABLE",
            "TAX_EXACT",
            "TAX_STRONG",
            "TAX_PROBABLE",
        }
        and signal.weight > 0
        for signal in signals
    )


__all__ = ["PairDecision", "build_pair_decision", "decision_with_resolution_state", "encode_match_trace", "materialize_pair_decision", "score_pair"]
