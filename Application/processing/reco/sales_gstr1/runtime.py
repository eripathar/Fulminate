from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, Mapping

import pandas as pd
from loguru import logger

from Application.mdlog import log_md, log_timed_phase
from Application.processing.algo.v2 import RecoConfig, ReconcileRequest, reconcile
from Application.processing.algo.v2.defaults import DEFAULT_TAX_AMOUNT_TOL
from Application.processing.reco.common.algo_config import normalize_books_reco_algo_config
from Application.processing.reco.common.two_way_reco_defaults import RECO_EXCEL_OPTIONS, RecoExcelFormatting
from Application.processing.reco.common.review_state import serialize_missing_period_plan
from Application.processing.reco.common.minimal_register import get_minimal_profile
from Application.processing.reco.common.minimal_result import build_minimal_reconcile_result

from .full_reco_rows import STATUS_BOOKS_ONLY, STATUS_EXACT, STATUS_GSTR1_ONLY, STATUS_PROBABLE, STATUS_STRONG
from .prep_sales import (
    SalesRecoWorkbookPayload,
    build_gstr1_dataset,
    build_sales_dataset,
    build_sales_workbook_payload,
    prepare_gstr1_dataframe,
    prepare_sales_dataframe,
)


@dataclass(frozen=True)
class SalesRecoV2PureResult:
    algo_result: object
    workbook_payload: SalesRecoWorkbookPayload
    sales_df: pd.DataFrame
    gstr1_df: pd.DataFrame
    counts_by_status: dict[str, int] = field(default_factory=dict)
    counts_by_algo_tier: dict[str, int] = field(default_factory=dict)
    counts_by_match_step: dict[str, int] = field(default_factory=dict)
    source_description: str = ""


def run_sales_gstr1_v2_pure(
    *,
    sales_df: pd.DataFrame,
    gstr1_rows: list[dict[str, object]],
    periods: list[str],
    progress_callback: Callable[[str], None] | None = None,
    source_description: str = "",
    algo_config: Mapping[str, object] | None = None,
    match_tolerance: float = 0.05,
    taxable_tolerance: float = 5.0,
    date_tolerance_days: int = 0,
    fuzzy_threshold: float = 0.90,
    strip_leading_zeros: bool = True,
    party_name_source: str = "books",
    review_state: Mapping[str, object] | None = None,
) -> SalesRecoV2PureResult:
    if "_prologue_row_id" not in sales_df.columns:
        sales_df = prepare_sales_dataframe(sales_df)
    if sales_df.empty:
        raise ValueError("Sales Register: No rows found")
    if not gstr1_rows:
        raise ValueError("GSTR1: No rows found")

    _report(progress_callback, "Creating engine rows")
    _report(progress_callback, "GSTR1 Sales Reco V2: Preparing datasets for algo...")
    with log_timed_phase("Sales vs GSTR1 | prepare algo datasets"):
        gstr1_df = prepare_gstr1_dataframe(list(gstr1_rows))
        normalized_algo_config = normalize_books_reco_algo_config(
            {key: value for key, value in dict(algo_config or {}).items() if key not in RECO_EXCEL_OPTIONS and key not in {"show_match_step", "show_algo_score", "show_suggested_3b"}}
            or {
                "tax_amount_tol": match_tolerance if match_tolerance is not None else DEFAULT_TAX_AMOUNT_TOL,
                "value_tier_small_abs_tol": taxable_tolerance,
                "date_tolerance_days": date_tolerance_days,
                "fuzzy_inv_threshold": fuzzy_threshold,
                "strip_leading_zeros": strip_leading_zeros,
            }
        )
        sales_prepped, sales_dataset = build_sales_dataset(
            sales_df,
            period=_first_period(periods),
            strip_leading_zeros=bool(normalized_algo_config["strip_leading_zeros"]),
            strip_fy_suffix=bool(normalized_algo_config["strip_fy_suffix"]),
        )
        gstr1_prepped, gstr1_dataset = build_gstr1_dataset(
            gstr1_df,
            period=_first_period(periods),
            strip_leading_zeros=bool(normalized_algo_config["strip_leading_zeros"]),
            strip_fy_suffix=bool(normalized_algo_config["strip_fy_suffix"]),
        )

    config = RecoConfig(anchor_dataset_id="books", **normalized_algo_config)

    _report(
        progress_callback,
        f"GSTR1 Sales Reco V2: Matching | sales_rows={len(sales_prepped)} | gstr1_rows={len(gstr1_prepped)} | source={source_description}",
    )
    with log_timed_phase("Sales vs GSTR1 | reconcile datasets"):
        if get_minimal_profile(sales_df) is not None:
            algo_result, _ = build_minimal_reconcile_result(
                books_df=sales_prepped,
                portal_df=gstr1_prepped,
                books_dataset=sales_dataset,
                portal_dataset=gstr1_dataset,
                review_state=dict(review_state or {}),
                progress_callback=progress_callback,
            )
        else:
            algo_result = reconcile(
                ReconcileRequest(datasets=[sales_dataset, gstr1_dataset], config=config),
                progress_callback=progress_callback,
            )
    _report(progress_callback, "Building Full Reco, summaries, and unmatched output")
    with log_timed_phase("Sales vs GSTR1 | build workbook payload"):
        workbook_payload = build_sales_workbook_payload(
            sales_df=sales_prepped,
            gstr1_df=gstr1_prepped,
            result=algo_result,
            party_name_source=party_name_source,
            include_source_only_sheets=bool(dict(algo_config or {}).get("sales_reco_include_source_only_sheets", True)),
        )
        workbook_payload = replace(
            workbook_payload,
            show_match_step=bool((algo_config or {}).get("show_match_step", False)),
            show_algo_score=bool((algo_config or {}).get("show_algo_score", False)),
            excel_formatting=RecoExcelFormatting.from_settings(algo_config),
        )
    return SalesRecoV2PureResult(
        algo_result=algo_result,
        workbook_payload=workbook_payload,
        sales_df=sales_prepped,
        gstr1_df=gstr1_prepped,
        counts_by_status=dict(workbook_payload.counts_by_status),
        counts_by_algo_tier=dict(workbook_payload.counts_by_algo_tier),
        counts_by_match_step=_count_match_steps(workbook_payload.full_reco),
        source_description=str(source_description or ""),
    )


def build_sales_reco_details(
    *,
    result: SalesRecoV2PureResult,
    review_state: dict[str, object] | None = None,
    missing_period_plan: object | None = None,
) -> dict[str, object]:
    full_reco = result.workbook_payload.full_reco if result.workbook_payload is not None else pd.DataFrame()
    rows = [_serialize_full_reco_row(row) for row in full_reco.to_dict("records")]
    return {
        "algo_version": "v2",
        "source_description": result.source_description,
        "counts_by_status": dict(result.counts_by_status),
        "counts_by_algo_tier": dict(result.counts_by_algo_tier),
        "counts_by_match_step": dict(result.counts_by_match_step),
        "missing_period_plan": serialize_missing_period_plan(missing_period_plan),
        "review_state": dict(review_state or {}),
        "matched_rows": [row for row in rows if row["status"] in {STATUS_EXACT, STATUS_STRONG, STATUS_PROBABLE}],
        "unmatched_books_rows": [row for row in rows if row["status"] == STATUS_BOOKS_ONLY],
        "unmatched_gstr1_rows": [row for row in rows if row["status"] == STATUS_GSTR1_ONLY],
        "trace_rows": [row for row in rows if row["trace_summary"]],
    }


def _count_match_steps(df: pd.DataFrame) -> dict[str, int]:
    if df.empty or "Match Step" not in df.columns:
        return {}
    counts: dict[str, int] = {}
    for value in df["Match Step"].fillna("").astype(str):
        key = value.strip()
        if not key:
            continue
        counts[key] = counts.get(key, 0) + 1
    return counts


def _serialize_full_reco_row(row: dict[str, object]) -> dict[str, object]:
    exact_text = str(row.get("exact matches") or "").strip()
    within_text = str(row.get("within tolerance") or "").strip()
    beyond_text = str(row.get("beyond tolerance") or "").strip()
    return {
        "books_serial_no": str(row.get("Books_S.No.") or "").strip(),
        "books_gstin": str(row.get("Books GSTIN") or "").strip(),
        "books_party_name": str(row.get("Books Recipient Name") or row.get("Party Name") or "").strip(),
        "books_invoice_number": str(row.get("Books Inv. No.") or "").strip(),
        "books_invoice_date": str(row.get("Books Inv. Dt.") or "").strip(),
        "gstr1_section": str(row.get("GSTR1 Section") or "").strip(),
        "gstr1_gstin": str(row.get("GSTR1 GSTIN") or "").strip(),
        "gstr1_party_name": str(row.get("GSTR1 Recipient Name") or row.get("Party Name") or "").strip(),
        "gstr1_invoice_number": str(row.get("GSTR1 Inv. No.") or "").strip(),
        "gstr1_invoice_date": str(row.get("GSTR1 Inv. Dt.") or "").strip(),
        "status": str(row.get("Status") or "").strip(),
        "status_display": str(row.get("Status") or "").strip(),
        "status_detail": str(row.get("Status Detail") or "").strip(),
        "match_step": str(row.get("Match Step") or "").strip(),
        "algo_tier": str(row.get("ALGO TIER") or "").strip(),
        "tier_cap_reason": str(row.get("Tier Cap Reason") or "").strip(),
        "algo_score": _to_float(row.get("ALGO SCORE")),
        "trace_exact_text": exact_text,
        "trace_within_tolerance_text": within_text,
        "trace_beyond_tolerance_text": beyond_text,
        "trace_summary": " | ".join(part for part in (exact_text, within_text, beyond_text) if part),
    }


def _to_float(value: object) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0


def _first_period(periods: list[str]) -> str:
    return str(periods[0]) if periods else ""


def _report(progress_callback: Callable[[str], None] | None, message: str) -> None:
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)


__all__ = ["SalesRecoV2PureResult", "build_sales_reco_details", "run_sales_gstr1_v2_pure"]
