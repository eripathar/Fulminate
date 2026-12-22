"""Run the app's E-Way Bill reconciliation against GSTR-1 or Sales Register.

The E-Invoice selection on this page is reserved for a later phase and
is not included in the current reconciliation run.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path
from typing import Callable

import pandas as pd

from Application.path_layout import recos_dir
from Application.processing.clients.identity import resolve_client_identity
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.core import ArtifactRef, RecoRequest, RecoResult, RunCard, ServiceResult, StageEnum, StatusEnum
from Application.processing.exporters.reco.outward_ewb import (
    resolve_outward_ewb_output_path,
    write_outward_ewb_workbook,
)
from Application.processing.reco.common.two_way_reco_defaults import RecoExcelFormatting
from Application.processing.ingestion.periods import get_fy_periods, period_to_fy
from Application.processing.reco.sales_gstr1.salesprologue import (
    apply_missing_invoice_value_action, apply_negative_rows_action, apply_split_invoice_aggregation, apply_tax_basis_review,
    collect_missing_invoice_value_rows, collect_negative_amount_rows, collect_split_invoice_groups, collect_tax_basis_conflict_rows,
    load_sales_source_dataframe, prepare_sales_prologue_dataframe,
)
from Application.processing.reco.common.review_state import build_books_reco_review_state, apply_books_reco_review_state
from Application.processing.reco.common.minimal_register import get_minimal_profile

from .ewb_adapter import load_ewb_source_rows, prepare_ewb_source
from .ewb_core import (
    COMPARISON_BOOKS,
    COMPARISON_GSTR1,
    _prepare_books_dataframe,
    _prepare_gstr1_dataframe,
)
from .ewb_runtime import run_ewb_reconciliation


@raw_file_run
def prepare_outward_reco_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
) -> ServiceResult[RecoResult]:
    periods = _periods(request)
    _raise_if_cancelled(stop_callback)
    missing_periods: list[str] = []
    review_state: dict[str, object] = {}
    if request.base_source_kind == COMPARISON_GSTR1:
        resolution = _resolve_gstr1(request, periods, progress_callback, allow_missing_periods=False)
        if resolution.missing_period_plan:
            missing_periods = list(resolution.missing_period_plan.missing_periods)
    if request.base_source_kind == COMPARISON_BOOKS:
        if request.purchase_rows:
            books_frame = prepare_sales_prologue_dataframe(pd.DataFrame(list(request.purchase_rows)))
        elif request.purchase_register_xlsx:
            books_frame = load_sales_source_dataframe(Path(request.purchase_register_xlsx))
        else:
            raise ValueError("Select a Sales Register workbook")
        review_state.update(build_books_reco_review_state(
            books_df=books_frame,
            missing_period_plan=None,
            allow_missing_periods_default=bool(request.allow_missing_periods),
            collect_negative_rows=collect_negative_amount_rows,
            collect_split_groups=lambda df, include_date: collect_split_invoice_groups(df, include_invoice_date=include_date),
            collect_tax_basis_rows=collect_tax_basis_conflict_rows,
            collect_missing_invoice_rows=collect_missing_invoice_value_rows,
        ))
    if missing_periods:
        review_state.update({
            "requires_input": True,
            "missing_period_plan": {
                "periods": missing_periods,
                "labels": ", ".join(missing_periods),
                "return_label": "GSTR1",
                "payload": {"GSTR1 ZIP": missing_periods},
            },
        })
    if review_state.get("minimal_matching_required"):
        review_state["requires_input"] = True
    result = RecoResult(
        reco_kind=request.reco_kind,
        periods=periods,
        present_sources=_source_names(request),
        missing_sources=["gstr1"] if missing_periods else [],
        review_state=review_state,
        summary={"requires_input": int(bool(review_state.get("requires_input")))},
    )
    status = StatusEnum.AWAITING_INPUT if review_state.get("requires_input") else StatusEnum.SUCCESS
    return ServiceResult(
        stage=StageEnum.RECO,
        status=status,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=status),
        message="Missing GSTR-1 periods require review" if missing_periods else "Outward EWB reconciliation ready to run",
    )


@raw_file_run
def run_outward_reco_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> ServiceResult[RecoResult]:
    periods = _periods(request)
    fy = str(request.fy or "").strip() or period_to_fy(periods[0])
    selected_periods = list(periods)
    selected_fy = fy
    period_warning = ""
    selected_gstin = extract_gstin_from_folder(request.gstin_folder)
    if not selected_gstin:
        raise ValueError("Could not identify the selected client GSTIN")
    if request.einv_paths:
        _report(progress_callback, "E-Invoice is reserved for Phase 2 and is not included in this run.")
    if not request.ewb_paths:
        raise ValueError("Select at least one E-Way Bill source")

    _raise_if_cancelled(stop_callback)
    comparison_df, comparison_kind, missing_periods = _load_comparison(
        request,
        periods=periods,
        selected_gstin=selected_gstin,
        progress_callback=progress_callback,
    )
    if missing_periods and not (request.allow_missing_periods or request.review_state.get("allow_missing_periods")):
        return prepare_outward_reco_service(request, progress_callback=progress_callback, stop_callback=stop_callback)

    _report(progress_callback, "EWB Reco: Loading selected E-Way Bill source...")
    ewb_rows = load_ewb_source_rows(request.ewb_paths, source_kind=request.ewb_source_kind)
    ewb_df = prepare_ewb_source(ewb_rows, selected_gstin=selected_gstin, fy=fy)
    if _ewb_candidate_count(ewb_df) == 0:
        detected_periods = _detected_ewb_periods(ewb_df)
        detected_fy = _dominant_fy(detected_periods)
        if detected_fy:
            fy = detected_fy
            periods = _periods_for_detected_fy(detected_periods, detected_fy)
            ewb_df = prepare_ewb_source(ewb_rows, selected_gstin=selected_gstin, fy=fy)
            period_warning = (
                f"Selected period/FY ({', '.join(selected_periods) or selected_fy}) has no EWB rows. "
                f"Using detected EWB FY {fy} ({', '.join(periods)}) and continuing."
            )
            multi_fy_warning = _multiple_detected_fy_warning(detected_periods, fy)
            if multi_fy_warning:
                period_warning = f"{period_warning} {multi_fy_warning}"
            _report(progress_callback, period_warning)
    _raise_if_cancelled(stop_callback)

    algo_config = {
        **dict(request.algo_config or {}),
        "export_party_name_source": (request.algo_config or {}).get("export_party_name_source", request.party_name_source),
        "tax_amount_tol": request.match_tolerance,
        "value_tier_small_abs_tol": request.taxable_tolerance,
        "date_tolerance_days": request.date_tolerance_days,
        "fuzzy_inv_threshold": request.fuzzy_threshold,
        "strip_leading_zeros": request.strip_leading_zeros,
    }
    result_payload = run_ewb_reconciliation(
        ewb_df=ewb_df,
        comparison_df=comparison_df,
        selected_gstin=selected_gstin,
        fy=fy,
        source_kind=request.ewb_source_kind,
        comparison_kind=comparison_kind,
        aggregate_split_ewb=False,
        aggregate_split_comparison=get_minimal_profile(comparison_df) is None,
        algo_config=algo_config,
        progress_callback=progress_callback,
        review_state=dict(request.review_state or {}),
    )
    _raise_if_cancelled(stop_callback)

    output_dir = recos_dir(request.base_dir, request.gstin_folder)
    output_dir.mkdir(parents=True, exist_ok=True)
    identity = resolve_client_identity(request.base_dir, request.gstin_folder)
    output_path = resolve_outward_ewb_output_path(output_dir, periods, business_name=identity.display_name, comparison_kind=comparison_kind)
    if output_path_callback:
        output_path_callback(output_path)
    write_outward_ewb_workbook(
        result_payload, output_path, progress_callback=progress_callback, stop_callback=stop_callback,
        export_metadata=dict(base_dir=request.base_dir, folder=request.gstin_folder, periods=periods),
        excel_formatting=RecoExcelFormatting.from_settings(algo_config),
    )

    counts = {
        str(row.get("Status") or ""): int(row.get("Count") or 0)
        for row in result_payload.status_summary.to_dict("records")
    }
    matched_rows = sum(counts.get(status, 0) for status in ("Exact", "Strong", "Probable"))
    base_only_rows = sum(
        counts.get(status, 0)
        for status in (
            "In GSTR1, Not in EWB",
            "EWB Missing (above threshold)",
            "EWB Missing - Export Review",
        )
    )
    portal_only_rows = sum(
        counts.get(status, 0)
        for status in (
            "In EWB, Not in GSTR1",
            "EWB Only - Non-standard Document",
            "Cancelled EWB",
            "Voluntary EWB - below threshold - no GSTR1 match",
            "Voluntary EWB - exempt HSN - no GSTR1 match",
        )
    )
    result = RecoResult(
        reco_kind=request.reco_kind,
        output_path=output_path,
        output_artifact=ArtifactRef(
            ref_id=f"outward_vs_ewb:{request.gstin_folder}:{output_path.name}",
            kind="workbook",
            label=output_path.name,
            path=output_path,
        ),
        sheet_names=["Summary", "Full Reco", "Comparison Source", "EWB Source"],
        periods=periods,
        present_sources=_source_names(request),
        missing_sources=["gstr1"] if missing_periods else [],
        summary={
            **counts,
            "matched_rows": matched_rows,
            "in books, not in GSTR1": base_only_rows,
            "in GSTR1, not in books": portal_only_rows,
            "comparison_rows": len(result_payload.gstr1_source.index),
            "ewb_rows": len(result_payload.ewb_source.index),
            "full_reco_rows": len(result_payload.full_reco.index),
        },
        details={
            "algo_version": "v2",
            "comparison_kind": comparison_kind,
            "ewb_source_kind": request.ewb_source_kind,
            "e_invoice_phase": "phase_2",
            "selected_fy": selected_fy,
            "effective_fy": fy,
            "selected_periods": selected_periods,
            "effective_periods": periods,
            "period_auto_corrected": bool(period_warning),
        },
    )
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.SUCCESS,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.SUCCESS),
        message=f"Outward EWB reconciliation complete: {output_path.name}",
        warnings=[period_warning] if period_warning else [],
        artifacts=[result.output_artifact],
    )


def _load_comparison(
    request: RecoRequest,
    *,
    periods: list[str],
    selected_gstin: str,
    progress_callback: Callable[[str], None] | None,
) -> tuple[pd.DataFrame, str, list[str]]:
    if request.base_source_kind == COMPARISON_BOOKS:
        if request.purchase_rows:
            frame = prepare_sales_prologue_dataframe(pd.DataFrame(list(request.purchase_rows)))
        elif request.purchase_register_xlsx:
            frame = load_sales_source_dataframe(Path(request.purchase_register_xlsx))
        else:
            raise ValueError("Select a Sales Register workbook")
        pending_review = build_books_reco_review_state(
            books_df=frame,
            missing_period_plan=None,
            allow_missing_periods_default=bool(request.allow_missing_periods),
            collect_negative_rows=collect_negative_amount_rows,
            collect_split_groups=lambda df, include_date: collect_split_invoice_groups(df, include_invoice_date=include_date),
            collect_tax_basis_rows=collect_tax_basis_conflict_rows,
            collect_missing_invoice_rows=collect_missing_invoice_value_rows,
        )
        if bool(pending_review.get("requires_input")) and not request.review_state:
            raise ValueError("Sales Register duplicate review is required before Outward reconciliation.")
        frame = apply_books_reco_review_state(
            frame,
            dict(request.review_state or {}),
            collect_negative_rows=collect_negative_amount_rows,
            collect_split_groups=lambda df, include_date: collect_split_invoice_groups(df, include_invoice_date=include_date),
            apply_negative_action=lambda df, row_ids, action: apply_negative_rows_action(df, row_ids=row_ids, action=action),
            apply_split_aggregation=lambda df, group_keys, include_date, taxable, taxes, invoice, date_selections: apply_split_invoice_aggregation(
                df, selected_group_keys=group_keys, include_invoice_date=include_date,
                aggregate_taxable_value=taxable, aggregate_taxes=taxes, aggregate_invoice_value=invoice,
                date_selections=date_selections,
            ),
            collect_tax_basis_rows=collect_tax_basis_conflict_rows,
            apply_tax_basis=apply_tax_basis_review,
            collect_missing_invoice_rows=collect_missing_invoice_value_rows,
            apply_missing_invoice_action=lambda df, row_ids, action: apply_missing_invoice_value_action(
                df, row_ids=row_ids, action=action
            ),
        )
        prepared = _prepare_books_dataframe(frame)
        if get_minimal_profile(frame) is not None and not request.review_state.get("minimal_matching_enabled"):
            raise ValueError("Minimal matching mode was not approved in the prologue.")
        return prepared, COMPARISON_BOOKS, []

    allow_missing = bool(request.allow_missing_periods or request.review_state.get("allow_missing_periods"))
    resolution = _resolve_gstr1(request, periods, progress_callback, allow_missing_periods=allow_missing)
    missing = list(resolution.missing_period_plan.missing_periods) if resolution.missing_period_plan else []
    rows = list(resolution.raw_rows)
    if not rows and not missing:
        raise ValueError("GSTR-1 is mandatory and no usable rows were found")
    return _prepare_gstr1_dataframe(rows, selected_gstin=selected_gstin), COMPARISON_GSTR1, missing


def _resolve_gstr1(
    request: RecoRequest,
    periods: list[str],
    progress_callback: Callable[[str], None] | None,
    *,
    allow_missing_periods: bool,
):
    from Application.processing.reco.sales_gstr1.source import resolve_gstr1_source

    return resolve_gstr1_source(
        base_dir=request.base_dir,
        gstin_folder=request.gstin_folder,
        periods=periods,
        progress_callback=progress_callback,
        allow_missing_periods=allow_missing_periods,
        manual_paths=list(request.gstr1_paths),
    )


def _periods(request: RecoRequest) -> list[str]:
    periods = [str(item).strip() for item in request.periods if str(item).strip()]
    return periods or list(get_fy_periods(str(request.fy or "").strip()))


def _ewb_candidate_count(frame: pd.DataFrame) -> int:
    if "Reco Candidate" not in frame.columns:
        return 0
    return int(frame["Reco Candidate"].fillna(False).astype(bool).sum())


def _detected_ewb_periods(frame: pd.DataFrame) -> list[str]:
    if "Period" not in frame.columns:
        return []
    periods = {
        str(period).strip()
        for period in frame["Period"].dropna().tolist()
        if str(period).strip()
    }
    return sorted(periods, key=_period_sort_key)


def _dominant_fy(periods: list[str]) -> str:
    counts = _detected_fy_counts(periods)
    if not counts:
        return ""
    return counts.most_common(1)[0][0]


def _detected_fy_counts(periods: list[str]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for period in periods:
        if len(period) != 6 or not period[:2].isdigit():
            continue
        try:
            counts[period_to_fy(period)] += 1
        except Exception:
            continue
    return counts


def _multiple_detected_fy_warning(periods: list[str], chosen_fy: str) -> str:
    counts = _detected_fy_counts(periods)
    if len(counts) <= 1:
        return ""
    parts = [
        f"{fy} ({count} period{'s' if count != 1 else ''})"
        for fy, count in counts.most_common()
    ]
    return (
        f"Multiple EWB FYs detected in selected files: {', '.join(parts)}. "
        f"Chose FY {chosen_fy} because it has the most EWB periods."
    )


def _periods_for_detected_fy(periods: list[str], fy: str) -> list[str]:
    period_set = {period for period in periods if period_to_fy(period) == fy}
    return [period for period in get_fy_periods(fy) if period in period_set] or get_fy_periods(fy)


def _period_sort_key(period: str) -> tuple[int, int]:
    try:
        fy = period_to_fy(period)
        fy_year = int(fy.split("-", 1)[0])
        month = int(period[:2])
        fiscal_index = month - 4 if month >= 4 else month + 8
        return fy_year, fiscal_index
    except Exception:
        return 9999, 99


def _source_names(request: RecoRequest) -> list[str]:
    base = "gstr1_manual_override" if request.base_source_kind == COMPARISON_GSTR1 and request.gstr1_paths else request.base_source_kind
    return [base, "ewb"] if request.ewb_paths else [base]


def _report(callback: Callable[[str], None] | None, message: str) -> None:
    if callback:
        callback(message)


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")


__all__ = ["prepare_outward_reco_service", "run_outward_reco_service"]
