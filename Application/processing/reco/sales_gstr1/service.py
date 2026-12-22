from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable

import pandas as pd
from loguru import logger

from Application.mdlog import log_md, log_timed_phase
from Application.processing.core import ArtifactRef, RecoRequest, RecoResult, RunCard, ServiceResult, StageEnum, StatusEnum
from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.reco.common import build_tier_summary, matched_tier_total
from Application.processing.reco.common.review_state import apply_books_reco_review_state, build_books_reco_review_state
from Application.processing.reco.purchase_2b.tally_vouchers import get_sheet_names

from .runtime import build_sales_reco_details, run_sales_gstr1_v2_pure
from .prep_sales import prepare_gstr1_dataframe
from Application.processing.reco.common.minimal_register import get_minimal_profile, minimal_candidate_pairs
from .salesprologue import (
    apply_missing_invoice_value_action,
    apply_negative_rows_action,
    apply_tax_basis_review,
    collect_tax_basis_conflict_rows,
    apply_split_invoice_aggregation,
    collect_negative_amount_rows,
    collect_missing_invoice_value_rows,
    collect_split_invoice_groups,
    load_sales_source_dataframe,
    prepare_sales_prologue_dataframe,
)
from .source import resolve_gstr1_source
from .workbook import resolve_output_path, write_sales_workbook

_MATCHED_ALGO_TIER_ORDER = ("Exact", "Strong", "Probable", "Mismatch")


def prepare_sales_vs_gstr1_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
) -> ServiceResult[RecoResult]:
    _raise_if_cancelled(stop_callback)
    periods = _resolve_periods(request)
    _report(progress_callback, f"GSTR1 Sales Reco V2: Preparing reco | months={len(periods)} | input={'rows' if request.purchase_rows else 'file'}")
    with log_timed_phase("Sales vs GSTR1 | load sales data"):
        sales_df = _load_sales_for_prologue(request)
    _raise_if_cancelled(stop_callback)
    with log_timed_phase("Sales vs GSTR1 | resolve GSTR1 source"):
        source_resolution = resolve_gstr1_source(
            base_dir=request.base_dir,
            gstin_folder=request.gstin_folder,
            periods=periods,
            progress_callback=progress_callback,
            allow_missing_periods=False,
            manual_paths=list(request.gstr1_paths),
        )
    with log_timed_phase("Sales vs GSTR1 | build review state"):
        review_state = build_books_reco_review_state(
            books_df=sales_df,
            missing_period_plan=source_resolution.missing_period_plan,
            allow_missing_periods_default=bool(request.allow_missing_periods),
            collect_negative_rows=collect_negative_amount_rows,
            collect_split_groups=lambda df, include_invoice_date: collect_split_invoice_groups(df, include_invoice_date=include_invoice_date),
            collect_tax_basis_rows=collect_tax_basis_conflict_rows,
            collect_missing_invoice_rows=collect_missing_invoice_value_rows,
        )
        if get_minimal_profile(sales_df) is not None and source_resolution.rows:
            _, ambiguous = minimal_candidate_pairs(
                sales_df,
                prepare_gstr1_dataframe(list(source_resolution.rows)),
                {**review_state, "minimal_candidate_strategy": "manual"},
            )
            review_state["minimal_ambiguous_groups"] = ambiguous
    result = RecoResult(
        reco_kind=request.reco_kind,
        periods=periods,
        present_sources=_present_sources(source_resolution.rows),
        missing_sources=["gstr1"] if source_resolution.missing_period_plan else [],
        summary={
            "sales_row_count": int(len(sales_df.index)),
            "gstr1_row_count": int(len(source_resolution.rows)),
            "requires_input": int(bool(review_state.get("requires_input"))),
        },
        review_state=review_state,
        details={
            "algo_version": "v2",
            "source_description": source_resolution.source_description,
            "counts_by_status": {},
            "counts_by_match_step": {},
            "missing_period_plan": review_state.get("missing_period_plan", {}),
            "matched_rows": [],
            "unmatched_books_rows": [],
            "unmatched_gstr1_rows": [],
            "trace_rows": [],
        },
    )
    status = StatusEnum.AWAITING_INPUT if bool(review_state.get("requires_input")) else StatusEnum.SUCCESS
    return ServiceResult(
        stage=StageEnum.RECO,
        status=status,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=status),
        message="Sales vs GSTR-1 review required" if status == StatusEnum.AWAITING_INPUT else "Sales vs GSTR-1 ready to run",
    )


def run_sales_vs_gstr1_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> ServiceResult[RecoResult]:
    _raise_if_cancelled(stop_callback)
    periods = _resolve_periods(request)
    _report(progress_callback, f"GSTR1 Sales Reco V2: Loading sales data | months={len(periods)} | input={'rows' if request.purchase_rows else 'file'}")
    with log_timed_phase("Sales vs GSTR1 | load sales data"):
        prepared_sales_df = _load_sales_for_prologue(request)
    with log_timed_phase("Sales vs GSTR1 | build pending review state"):
        pending_review_state = build_books_reco_review_state(
            books_df=prepared_sales_df,
            missing_period_plan=None,
            allow_missing_periods_default=bool(request.allow_missing_periods),
            collect_negative_rows=collect_negative_amount_rows,
            collect_split_groups=lambda df, include_invoice_date: collect_split_invoice_groups(df, include_invoice_date=include_invoice_date),
            collect_tax_basis_rows=collect_tax_basis_conflict_rows,
            collect_missing_invoice_rows=collect_missing_invoice_value_rows,
        )
    if bool(pending_review_state.get("requires_input")) and not request.review_state:
        prepare_result = prepare_sales_vs_gstr1_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
        prepare_result.message = "Sales vs GSTR-1 requires review before run"
        return prepare_result

    allow_missing_periods = bool(request.review_state.get("allow_missing_periods", request.allow_missing_periods))
    with log_timed_phase("Sales vs GSTR1 | resolve GSTR1 source"):
        source_resolution = resolve_gstr1_source(
            base_dir=request.base_dir,
            gstin_folder=request.gstin_folder,
            periods=periods,
            progress_callback=progress_callback,
            allow_missing_periods=allow_missing_periods,
            manual_paths=list(request.gstr1_paths),
        )
    if source_resolution.missing_period_plan is not None and not allow_missing_periods:
        prepare_result = prepare_sales_vs_gstr1_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
        prepare_result.message = "Sales vs GSTR-1 missing periods require review before run"
        return prepare_result

    with log_timed_phase("Sales vs GSTR1 | apply review state"):
        sales_ready_df = apply_books_reco_review_state(
            prepared_sales_df,
            dict(request.review_state or {}),
            collect_negative_rows=collect_negative_amount_rows,
            collect_split_groups=lambda df, include_invoice_date: collect_split_invoice_groups(df, include_invoice_date=include_invoice_date),
            apply_negative_action=lambda df, row_ids, action: apply_negative_rows_action(df, row_ids=row_ids, action=action),
            apply_split_aggregation=lambda df, selected_group_keys, include_invoice_date, aggregate_taxable_value, aggregate_taxes, aggregate_invoice_value, date_selections: apply_split_invoice_aggregation(
                df,
                selected_group_keys=selected_group_keys,
                include_invoice_date=include_invoice_date,
                aggregate_taxable_value=aggregate_taxable_value,
                aggregate_taxes=aggregate_taxes,
                aggregate_invoice_value=aggregate_invoice_value,
                date_selections=date_selections,
            ),
            collect_tax_basis_rows=collect_tax_basis_conflict_rows,
            apply_tax_basis=apply_tax_basis_review,
            collect_missing_invoice_rows=collect_missing_invoice_value_rows,
            apply_missing_invoice_action=lambda df, row_ids, action: apply_missing_invoice_value_action(
                df, row_ids=row_ids, action=action
            ),
        )
    _raise_if_cancelled(stop_callback)
    with log_timed_phase("Sales vs GSTR1 | run match engine"):
        pure_result = run_sales_gstr1_v2_pure(
            sales_df=sales_ready_df,
            gstr1_rows=list(source_resolution.rows),
            periods=periods,
            progress_callback=progress_callback,
            source_description=source_resolution.source_description,
            algo_config=request.algo_config,
            match_tolerance=request.match_tolerance,
            taxable_tolerance=request.taxable_tolerance,
            date_tolerance_days=request.date_tolerance_days,
            fuzzy_threshold=request.fuzzy_threshold,
            strip_leading_zeros=request.strip_leading_zeros,
            party_name_source=request.party_name_source,
            review_state=dict(request.review_state or {}),
        )
    _raise_if_cancelled(stop_callback)
    out_path = resolve_output_path(base_dir=Path(request.base_dir), gstin_folder=request.gstin_folder, periods=periods, out_dir=None)
    if output_path_callback:
        output_path_callback(Path(out_path))
    _raise_if_cancelled(stop_callback)
    with log_timed_phase("Sales vs GSTR1 | write workbook"):
        write_sales_workbook(payload=pure_result.workbook_payload, out_path=out_path, progress_callback=progress_callback, stop_callback=stop_callback, export_metadata=dict(base_dir=request.base_dir, folder=request.gstin_folder, periods=periods))
    _raise_if_cancelled(stop_callback)
    sheet_names = _safe_get_sheet_names(Path(out_path))
    result = RecoResult(
        reco_kind=request.reco_kind,
        output_path=Path(out_path),
        output_artifact=ArtifactRef(
            ref_id=f"sales_vs_gstr1:{request.gstin_folder}:{Path(out_path).name}",
            kind="workbook",
            label=Path(out_path).name,
            path=Path(out_path),
        ),
        sheet_names=sheet_names,
        periods=periods,
        present_sources=_present_sources(source_resolution.rows),
        missing_sources=["gstr1"] if source_resolution.missing_period_plan else [],
        summary=build_tier_summary(pure_result.counts_by_algo_tier, _MATCHED_ALGO_TIER_ORDER),
        review_state=dict(request.review_state or {}),
        details=build_sales_reco_details(
            result=pure_result,
            review_state=dict(request.review_state or {}),
            missing_period_plan=source_resolution.missing_period_plan,
        ),
    )
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.SUCCESS,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.SUCCESS),
        message=f"Sales vs GSTR-1 reconciliation complete: {Path(out_path).name}",
        artifacts=[result.output_artifact] if result.output_artifact is not None else [],
    )


def _resolve_periods(request: RecoRequest) -> list[str]:
    periods = [str(period).strip() for period in list(request.periods or []) if str(period).strip()]
    if periods:
        return periods
    return list(get_fy_periods(str(request.fy or "").strip()))


def _load_sales_for_prologue(request: RecoRequest) -> pd.DataFrame:
    if request.purchase_rows:
        frame = pd.DataFrame(list(request.purchase_rows))
        if "_prologue_row_id" in frame.columns:
            return frame.copy()
        return prepare_sales_prologue_dataframe(frame)
    if request.purchase_register_xlsx is None:
        raise ValueError("sales_vs_gstr1 requires sales input")
    return load_sales_source_dataframe(Path(request.purchase_register_xlsx))


def _present_sources(gstr1_rows: list[dict[str, object]]) -> list[str]:
    sources = {"sales_register"}
    if gstr1_rows:
        sources.add("gstr1")
    return sorted(sources)


def _matched_algo_tier_total(counts_by_algo_tier: dict[str, int]) -> int:
    return matched_tier_total(counts_by_algo_tier, _MATCHED_ALGO_TIER_ORDER)


def _safe_get_sheet_names(path: Path) -> list[str]:
    try:
        return [str(name) for name in get_sheet_names(path)]
    except Exception:
        return []


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")


def _report(progress_callback: Callable[[str], None] | None, message: str) -> None:
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)


__all__ = ["prepare_sales_vs_gstr1_service", "run_sales_vs_gstr1_service"]
