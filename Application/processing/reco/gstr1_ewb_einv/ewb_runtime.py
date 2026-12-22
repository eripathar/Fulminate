"""Pure EWB reconciliation coordinator using shared algo v2 and existing adapters."""

from __future__ import annotations

from typing import Callable, Mapping

import pandas as pd

from Application.processing.algo.v2 import RecoConfig, ReconcileRequest, reconcile
from Application.processing.algo.v2.prologue import RECO_ROW_ID_COLUMN
from Application.processing.reco.common.algo_config import normalize_books_reco_algo_config
from Application.processing.reco.common.minimal_result import build_reversed_minimal_reconcile_result

from .ewb_core import (
    COMPARISON_BOOKS,
    COMPARISON_GSTR1,
    ROBUST_DATE_TOLERANCE_DAYS,
    EwbDemoResult,
    _aggregate_ewb,
    _aggregate_gstr1,
    _apply_unique_document_aliases,
    _build_b2c_summary,
    _build_bill_of_supply_summary,
    _build_department_comparison,
    _build_duplicate_review,
    _build_ewb_dataset,
    _build_exceptions,
    _build_full_reco,
    _build_gstr1_dataset,
    _build_partywise,
    _build_status_summary,
    _classify_comparison_rows,
)


def run_ewb_reconciliation(
    *,
    ewb_df: pd.DataFrame,
    comparison_df: pd.DataFrame,
    selected_gstin: str,
    fy: str,
    source_kind: str,
    comparison_kind: str,
    aggregate_split_ewb: bool = False,
    aggregate_split_comparison: bool = True,
    algo_config: Mapping[str, object] | None = None,
    progress_callback: Callable[[str], None] | None = None,
    review_state: Mapping[str, object] | None = None,
) -> EwbDemoResult:
    comparison_kind = str(comparison_kind or COMPARISON_GSTR1).strip().lower()
    if comparison_kind not in {COMPARISON_GSTR1, COMPARISON_BOOKS}:
        raise ValueError(f"Unknown comparison kind: {comparison_kind}")

    comparison_df = _classify_comparison_rows(comparison_df)
    ewb_df, comparison_df, alias_review = _apply_unique_document_aliases(ewb_df, comparison_df)
    primary_ewb = ewb_df[ewb_df["Reco Candidate"]].copy()
    invoice_comparison = comparison_df[
        comparison_df["section"].isin({"B2B", "B2CL", "EXP", "CDNR", "CDNUR", "BOOKS"})
    ].copy()
    if aggregate_split_ewb:
        primary_ewb = _aggregate_ewb(primary_ewb)
    if aggregate_split_comparison:
        invoice_comparison = _aggregate_gstr1(invoice_comparison)
    if primary_ewb.empty:
        available_periods = sorted(
            str(period)
            for period in ewb_df.get("Period", pd.Series(dtype=object)).dropna().unique().tolist()
            if str(period).strip()
        )
        available_text = ", ".join(available_periods) or "none"
        raise ValueError(
            f"No EWB rows are available for selected FY {fy}. "
            f"Available EWB periods in selected files: {available_text}."
        )

    _report(progress_callback, "Creating engine rows")
    _report(progress_callback, "EWB Reco: Preparing shared algo v2 datasets...")
    primary_ewb, ewb_dataset = _build_ewb_dataset(primary_ewb, fy=fy)
    invoice_comparison, comparison_dataset = _build_gstr1_dataset(invoice_comparison, fy=fy)
    normalized_config = normalize_books_reco_algo_config(
        {"date_tolerance_days": ROBUST_DATE_TOLERANCE_DAYS, **dict(algo_config or {})}
    )
    _report(progress_callback, "EWB Reco: Matching EWB against outward source...")
    if any(str(column).startswith("_minimal_has_") for column in invoice_comparison.columns):
        algo_result, _ = build_reversed_minimal_reconcile_result(
            sparse_df=invoice_comparison,
            anchor_df=primary_ewb,
            sparse_dataset=comparison_dataset,
            anchor_dataset=ewb_dataset,
            review_state=dict(review_state or {}),
            progress_callback=progress_callback,
        )
    else:
        algo_result = reconcile(
            ReconcileRequest(
                datasets=[ewb_dataset, comparison_dataset],
                config=RecoConfig(anchor_dataset_id="ewb", **normalized_config),
            ),
            progress_callback=progress_callback,
        )
    _report(progress_callback, "Building Full Reco, summaries, and unmatched output")
    full_reco = _build_full_reco(
        result=algo_result,
        ewb_df=primary_ewb,
        gstr1_df=invoice_comparison,
        selected_gstin=selected_gstin,
        comparison_kind=comparison_kind,
    )
    exceptions = _build_exceptions(
        ewb_df=ewb_df,
        gstr1_df=comparison_df,
        full_reco=full_reco,
        selected_gstin=selected_gstin,
    )
    return EwbDemoResult(
        full_reco=full_reco,
        exceptions=exceptions,
        ewb_source=ewb_df.drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore"),
        gstr1_source=comparison_df.drop(columns=[RECO_ROW_ID_COLUMN], errors="ignore"),
        status_summary=_build_status_summary(full_reco),
        department_comparison=_build_department_comparison(ewb_df, comparison_df, comparison_label="Sales Books" if comparison_kind == COMPARISON_BOOKS else "GSTR-1"),
        bill_of_supply_summary=_build_bill_of_supply_summary(ewb_df, comparison_df, comparison_label="Sales Books" if comparison_kind == COMPARISON_BOOKS else "GSTR-1"),
        b2c_summary=_build_b2c_summary(ewb_df, comparison_df),
        partywise=_build_partywise(full_reco, ewb_df),
        export_alias_review=alias_review,
        duplicate_review=_build_duplicate_review(ewb_df),
        meta={
            "party_name_source": (algo_config or {}).get("export_party_name_source"),
            "selected_gstin": selected_gstin,
            "fy": fy,
            "source_kind": source_kind,
            "ewb_rows": len(ewb_df.index),
            "gstr1_rows": len(comparison_df.index),
            "primary_ewb_rows": len(primary_ewb.index),
            "comparison_kind": comparison_kind,
            "comparison_label": "Sales Books" if comparison_kind == COMPARISON_BOOKS else "GSTR-1",
            "aggregate_split_ewb": aggregate_split_ewb,
            "aggregate_split_gstr1": aggregate_split_comparison,
        },
    )


def _report(callback: Callable[[str], None] | None, message: str) -> None:
    if callback:
        callback(message)


__all__ = ["run_ewb_reconciliation"]
