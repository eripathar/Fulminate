from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Callable

from loguru import logger

from Application.mdlog import log_md, log_timed_phase
from Application.path_layout import recos_dir
from Application.processing.core import ArtifactRef, RecoRequest, RecoResult, RunCard, ServiceResult, StageEnum, StatusEnum
from Application.processing.clients.identity import resolve_client_identity
from Application.processing.reco.common.output_paths import next_named_reco_output
from Application.processing.reco.common import build_tier_summary, matched_tier_total
from Application.processing.reco.purchase_2b.purchase_workbook import write_purchase_workbook
from Application.processing.source_files.xlsx_workbook import staged_export_workbook
from Application.processing.reco.purchase_2b.purchaseprologue import (
    apply_split_invoice_aggregation,
    collect_split_invoice_groups,
)
from Application.processing.reco.purchase_2b.runtime import build_purchase_reco_details, run_purchase_2b_v2_pure
from Application.processing.reco.common.register_import import refresh_import_tax_basis
from Application.processing.reco.common.minimal_register import (
    build_minimal_review_state,
    minimal_candidate_pairs,
)
from Application.processing.reco.common.review_decisions import (
    resolve_selected_values,
    selection_contains,
    selection_policy,
    tax_basis_selections,
)

from .input_adapter import normalize_negative_amounts, select_canonical_sources, to_satellite_rows
from .randomprologue import (
    apply_random_missing_invoice_review,
    apply_random_tax_basis_review,
    collect_random_missing_invoice_rows,
    collect_random_tax_basis_rows,
    load_random_source_dataframe,
)
from .workbook_labels import apply_random_labels_to_workbook, random_reco_progress_adapter

_LABEL_MAX_LENGTH = 12
_DEFAULT_ANCHOR_LABEL = "Dataset 1"
_DEFAULT_SATELLITE_LABEL = "Dataset 2"
_RANDOM_RECO_DROP_FULL_RECO_HEADERS = {"3B Taxbl. Val.", "3B IGST", "3B CGST", "3B SGST", "2B Month"}


def prepare_random_reco_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
) -> ServiceResult[RecoResult]:
    _raise_if_cancelled(stop_callback)
    _report(progress_callback, "Random Reco: preparing inputs.")
    with log_timed_phase("Random Reco | load input files"):
        anchor_df = load_random_source_dataframe(Path(request.anchor_path))
        satellite_df = load_random_source_dataframe(Path(request.satellite_1_path))
    _raise_if_cancelled(stop_callback)
    _report(progress_callback, "Random Reco: validated anchor and satellite inputs.")
    anchor_groups = collect_split_invoice_groups(anchor_df, include_invoice_date=False)
    satellite_groups = collect_split_invoice_groups(satellite_df, include_invoice_date=False)
    review_state = _random_review_state(anchor_df, satellite_df, anchor_groups, satellite_groups)
    anchor_label = _clean_label(request.anchor_label, _DEFAULT_ANCHOR_LABEL)
    satellite_label = _clean_label(request.satellite_1_label, _DEFAULT_SATELLITE_LABEL)
    if not review_state["requires_input"]:
        anchor_df, _ = normalize_negative_amounts(anchor_df)
        satellite_df, _ = normalize_negative_amounts(satellite_df)
        anchor_df = refresh_import_tax_basis(anchor_df)
        satellite_df = refresh_import_tax_basis(satellite_df)
        canonical = select_canonical_sources(anchor_df, anchor_label, satellite_df, satellite_label)
        review_state.update(_random_minimal_review_state(canonical, {}))
    result = RecoResult(
        reco_kind=request.reco_kind,
        present_sources=["anchor", "satellite_1"],
        summary={
            "anchor_row_count": int(len(anchor_df.index)),
            "satellite_1_row_count": int(len(satellite_df.index)),
            "requires_input": int(bool(review_state["requires_input"])),
        },
        review_state=review_state,
        details={
            "source_labels": {
                "anchor": anchor_label,
                "satellite_1": satellite_label,
            }
        },
    )
    status = StatusEnum.AWAITING_INPUT if review_state["requires_input"] else StatusEnum.SUCCESS
    return ServiceResult(
        stage=StageEnum.RECO,
        status=status,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=status),
        message="Random Reco review required" if review_state["requires_input"] else "Random Reco ready to run",
    )


def run_random_reco_service(
    request: RecoRequest,
    *,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    output_path_callback: Callable[[Path], None] | None = None,
) -> ServiceResult[RecoResult]:
    _raise_if_cancelled(stop_callback)
    anchor_label = _clean_label(request.anchor_label, _DEFAULT_ANCHOR_LABEL)
    satellite_label = _clean_label(request.satellite_1_label, _DEFAULT_SATELLITE_LABEL)
    if anchor_label == satellite_label:
        raise ValueError("Dataset names must be different.")
    _report(progress_callback, "Random Reco: loading anchor and satellite files.")
    with log_timed_phase("Random Reco | load input files"):
        anchor_df = load_random_source_dataframe(Path(request.anchor_path))
        satellite_df = load_random_source_dataframe(Path(request.satellite_1_path))
    _report(progress_callback, "Preparing duplicate groups")
    with log_timed_phase("Random Reco | duplicate grouping"):
        anchor_groups = collect_split_invoice_groups(anchor_df, include_invoice_date=False)
        satellite_groups = collect_split_invoice_groups(satellite_df, include_invoice_date=False)
        has_tax_conflicts = bool(collect_random_tax_basis_rows(anchor_df) or collect_random_tax_basis_rows(satellite_df))
        has_missing_values = bool(
            collect_random_missing_invoice_rows(anchor_df)
            or collect_random_missing_invoice_rows(satellite_df)
        )
    review = dict(request.review_state or {})
    if (anchor_groups or satellite_groups or has_tax_conflicts or has_missing_values) and not review.get("duplicate_review_accepted"):
        prepared = prepare_random_reco_service(request, progress_callback=progress_callback, stop_callback=stop_callback)
        prepared.message = "Random Reco requires duplicate review before run"
        return prepared
    if review.get("duplicate_review_accepted"):
        _report(progress_callback, "Applying review decisions")
        with log_timed_phase("Random Reco | apply review"):
            _mark_reviewed_unmerged_groups(anchor_df, anchor_groups, review, "anchor")
            _mark_reviewed_unmerged_groups(satellite_df, satellite_groups, review, "satellite")
            anchor_df = apply_split_invoice_aggregation(
                anchor_df,
                selected_group_keys=_random_selected_groups(review, "anchor", anchor_groups),
                include_invoice_date=False,
                aggregate_taxable_value=bool(review.get("anchor_split_consolidate_taxable_value", True)),
                aggregate_taxes=bool(review.get("anchor_split_consolidate_taxes", True)),
                aggregate_invoice_value=bool(review.get("anchor_split_aggregate_invoice_value", True)),
                date_selections=_random_date_selections(review, "anchor"),
            )
            satellite_df = apply_split_invoice_aggregation(
                satellite_df,
                selected_group_keys=_random_selected_groups(review, "satellite", satellite_groups),
                include_invoice_date=False,
                aggregate_taxable_value=bool(review.get("satellite_split_consolidate_taxable_value", True)),
                aggregate_taxes=bool(review.get("satellite_split_consolidate_taxes", True)),
                aggregate_invoice_value=bool(review.get("satellite_split_aggregate_invoice_value", True)),
                date_selections=_random_date_selections(review, "satellite"),
            )
            for scope, frame in (("anchor", anchor_df), ("satellite", satellite_df)):
                missing_rows = collect_random_missing_invoice_rows(frame)
                missing_policy = selection_policy(review, f"{scope}_missing_invoice_value")
                row_ids = missing_policy or [
                    int(value) for value in resolve_selected_values(
                        missing_rows,
                        key="row_id",
                        policy=None,
                        legacy=list(review.get(f"{scope}_missing_invoice_value_row_ids") or []),
                    )
                ]
                updated = apply_random_missing_invoice_review(
                    frame,
                    row_ids,
                    str(review.get(f"{scope}_missing_invoice_value_action") or "keep"),
                )
                if scope == "anchor":
                    anchor_df = updated
                else:
                    satellite_df = updated
    _raise_if_cancelled(stop_callback)
    _report(progress_callback, "Normalizing matching fields")
    with log_timed_phase("Random Reco | normalize matching fields"):
        anchor_df, anchor_negative_count = normalize_negative_amounts(anchor_df)
        satellite_df, satellite_negative_count = normalize_negative_amounts(satellite_df)
        anchor_df = refresh_import_tax_basis(anchor_df)
        satellite_df = refresh_import_tax_basis(satellite_df)
        if review:
            anchor_df = apply_random_tax_basis_review(anchor_df, _random_tax_selections(review, "anchor"))
            satellite_df = apply_random_tax_basis_review(satellite_df, _random_tax_selections(review, "satellite"))
    if anchor_negative_count or satellite_negative_count:
        _report(
            progress_callback,
            (
                "Random Reco: normalized negative amount rows for matching | "
                f"anchor_rows={anchor_negative_count} | satellite_rows={satellite_negative_count}"
            ),
        )
    canonical = select_canonical_sources(anchor_df, anchor_label, satellite_df, satellite_label)
    minimal_review = {} if review.get("minimal_matching_enabled") else _random_minimal_review_state(canonical, review)
    if minimal_review.get("requires_input") and not review.get("minimal_matching_enabled"):
        result = RecoResult(
            reco_kind=request.reco_kind,
            present_sources=["anchor", "satellite_1"],
            summary={"requires_input": 1},
            review_state=minimal_review,
            details={"source_labels": {"anchor": anchor_label, "satellite_1": satellite_label}},
        )
        return ServiceResult(
            stage=StageEnum.RECO,
            status=StatusEnum.AWAITING_INPUT,
            data=result,
            run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.AWAITING_INPUT),
            message="Random Reco minimal matching review required",
        )
    _report(progress_callback, f"Random Reco: canonical engine direction is {canonical.anchor_label} → {canonical.satellite_label}.")
    _report(progress_callback, "Creating engine rows")
    with log_timed_phase("Random Reco | create engine rows"):
        satellite_rows = to_satellite_rows(canonical.satellite_df, satellite_label=canonical.satellite_label)
    random_progress_callback = random_reco_progress_adapter(
        progress_callback,
        anchor_label=canonical.anchor_label,
        satellite_label=canonical.satellite_label,
    )
    with log_timed_phase("Random Reco | run match engine"):
        pure_result = run_purchase_2b_v2_pure(
            purchase_df=canonical.anchor_df,
            two_b_rows=satellite_rows,
            periods=[],
            progress_callback=random_progress_callback,
            source_description="manual_random_reco",
            algo_config=request.algo_config,
            match_tolerance=request.match_tolerance,
            taxable_tolerance=request.taxable_tolerance,
            date_tolerance_days=request.date_tolerance_days,
            fuzzy_threshold=request.fuzzy_threshold,
            strip_leading_zeros=request.strip_leading_zeros,
            party_name_source=request.party_name_source,
            stop_callback=stop_callback,
            manual_satellite_import=True,
            review_state=review,
        )
    identity = resolve_client_identity(request.base_dir, request.gstin_folder)
    out_dir = recos_dir(request.base_dir, request.gstin_folder)
    source_tag = f"{_filename_label(canonical.anchor_label)} vs {_filename_label(canonical.satellite_label)}"
    out_path = next_named_reco_output(out_dir, "Random Reco", source_tag, identity.display_name)
    if output_path_callback:
        output_path_callback(Path(out_path))
    _raise_if_cancelled(stop_callback)
    _report(random_progress_callback, "Building Full Reco and summaries")
    with log_timed_phase("Random Reco | build Full Reco output"):
        random_full_reco = pure_result.workbook_payload.full_reco.drop(columns=list(_RANDOM_RECO_DROP_FULL_RECO_HEADERS), errors="ignore")
    _report(random_progress_callback, "Writing workbook")
    payload = replace(pure_result.workbook_payload, full_reco=random_full_reco, show_suggested_3b=False, purchase_document_columns=False)
    expected = payload.comparison_sheet_names(separate_sheets=("In books, not in 2B", "In 2B, not in books"))
    with staged_export_workbook(out_path, expected_sheets=expected, stop_callback=stop_callback) as staged:
        with log_timed_phase("Random Reco | write workbook"):
            write_purchase_workbook(payload=payload, out_path=staged, progress_callback=random_progress_callback,
                                    stop_callback=stop_callback, export_metadata=dict(base_dir=request.base_dir, folder=request.gstin_folder))
        _raise_if_cancelled(stop_callback)
        with log_timed_phase("Random Reco | relabel workbook"):
            apply_random_labels_to_workbook(staged, anchor_label=canonical.anchor_label, satellite_label=canonical.satellite_label,
                                            progress_callback=random_progress_callback, expected_sheets=expected, summary_client=identity)
    _report(random_progress_callback, "Building API result rows")
    with log_timed_phase("Random Reco | build API result rows"):
        details = build_purchase_reco_details(result=pure_result, review_state=review, missing_period_plan=None)
    details["source_labels"] = {"anchor": canonical.anchor_label, "satellite_1": canonical.satellite_label}
    details["canonical_anchor_origin"] = canonical.anchor_origin
    result = RecoResult(
        reco_kind=request.reco_kind,
        output_path=Path(out_path),
        output_artifact=ArtifactRef(
            ref_id=f"random_reco:{request.gstin_folder}:{Path(out_path).name}",
            kind="workbook",
            label=Path(out_path).name,
            path=Path(out_path),
        ),
        present_sources=["anchor", "satellite_1"],
        summary=build_tier_summary(pure_result.counts_by_algo_tier, ("Exact", "Strong", "Probable", "Mismatch")),
        details=details,
    )
    return ServiceResult(
        stage=StageEnum.RECO,
        status=StatusEnum.SUCCESS,
        data=result,
        run_card=RunCard(stage=StageEnum.RECO, status=StatusEnum.SUCCESS),
        message=f"Random Reco complete: {Path(out_path).name}",
        artifacts=[result.output_artifact] if result.output_artifact is not None else [],
    )


def _clean_label(value: str, fallback: str) -> str:
    cleaned = str(value or "").strip()[:_LABEL_MAX_LENGTH]
    return cleaned or fallback


def _filename_label(value: str) -> str:
    cleaned = "".join(char if char.isalnum() else " " for char in value).strip()
    return " ".join(cleaned.split()) or "Dataset"


def _matched_algo_tier_total(counts_by_algo_tier: dict[str, int]) -> int:
    return matched_tier_total(counts_by_algo_tier, ("Exact", "Strong", "Probable", "Mismatch"))


def _random_review_state(anchor_df, satellite_df, anchor_groups, satellite_groups) -> dict[str, object]:
    """Keep source groups separate: row ids overlap between user files."""
    anchor_tax_rows = collect_random_tax_basis_rows(anchor_df)
    satellite_tax_rows = collect_random_tax_basis_rows(satellite_df)
    anchor_missing_rows = collect_random_missing_invoice_rows(anchor_df)
    satellite_missing_rows = collect_random_missing_invoice_rows(satellite_df)
    return {
        "requires_input": bool(
            anchor_groups or satellite_groups or anchor_tax_rows or satellite_tax_rows
            or anchor_missing_rows or satellite_missing_rows
        ),
        "anchor_split_groups_without_date": anchor_groups,
        "satellite_split_groups_without_date": satellite_groups,
        "anchor_tax_basis_rows": anchor_tax_rows,
        "satellite_tax_basis_rows": satellite_tax_rows,
        "anchor_missing_invoice_value_rows": anchor_missing_rows,
        "satellite_missing_invoice_value_rows": satellite_missing_rows,
    }


def _random_tax_selections(review: dict[str, object], scope: str) -> dict[str, object]:
    scoped = {
        "tax_basis_selections": dict(review.get(f"{scope}_tax_basis_selections") or {}),
        "tax_basis_default": review.get(f"{scope}_tax_basis_default", ""),
        "tax_basis_overrides": dict(review.get(f"{scope}_tax_basis_overrides") or {}),
    }
    return tax_basis_selections(scoped)


def _random_date_selections(review: dict[str, object], scope: str) -> dict[str, object]:
    selections = dict(review.get(f"{scope}_split_date_selections") or {})
    default = str(review.get(f"{scope}_split_date_default") or "").strip().lower()
    if default in {"earliest", "latest"}:
        selections["__default__"] = default
    return selections


def _random_minimal_review_state(canonical, prior_review: dict[str, object]) -> dict[str, object]:
    minimal_state = build_minimal_review_state(canonical.anchor_df)
    if not minimal_state:
        return {}
    _, ambiguous = minimal_candidate_pairs(
        canonical.anchor_df,
        canonical.satellite_df,
        {**minimal_state, "minimal_candidate_strategy": "manual"},
    )
    return {
        **prior_review,
        **minimal_state,
        "requires_input": True,
        "minimal_ambiguous_groups": ambiguous,
        "minimal_source_origin": canonical.anchor_origin,
        "minimal_source_label": canonical.anchor_label,
    }


def _random_selected_groups(review: dict[str, object], scope: str, groups):
    return resolve_selected_values(
        groups,
        key="group_key",
        policy=selection_policy(review, f"{scope}_grouping"),
        legacy=list(review.get(f"{scope}_split_selected_group_keys") or []),
    )


def _mark_reviewed_unmerged_groups(df, groups, review: dict[str, object], scope: str) -> None:
    policy = selection_policy(review, f"{scope}_grouping")
    legacy = {str(value) for value in list(review.get(f"{scope}_split_selected_group_keys") or [])}
    for group in groups:
        selected = (
            selection_contains(policy, group["group_key"], group)
            if policy is not None
            else group["group_key"] in legacy
        )
        if selected:
            continue
        mask = df["_prologue_row_id"].isin(group["row_ids"])
        df.loc[mask, "Prologue Note"] = df.loc[mask, "Prologue Note"].apply(
            lambda value: f"{str(value).strip()}; Duplicate group reviewed — kept separate".strip("; ")
        )


def _raise_if_cancelled(stop_callback: Callable[[], bool] | None) -> None:
    if stop_callback and stop_callback():
        raise asyncio.CancelledError("Reco cancelled by user")


def _report(progress_callback: Callable[[str], None] | None, message: str) -> None:
    logger.info(message)
    log_md("info", message)
    if progress_callback:
        progress_callback(message)


__all__ = ["prepare_random_reco_service", "run_random_reco_service"]
