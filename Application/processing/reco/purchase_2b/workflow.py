"""Public workflow facade for purchase-vs-2B reconciliation on algo v2."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Optional

import pandas as pd

from Application.processing.conso.gstr2b import MissingTwoBDataError, collect_gstr2b_conso_rows
from Application.processing.reco.missing_periods import MissingPeriodDownloadPlan, build_missing_period_download_plan

from .prep_purchase import (
    PurchaseRecoWorkbookPayload,
    build_purchase_workbook_payload,
    load_purchase_dataframe,
    prepare_purchase_dataframe,
)
from .purchase_workbook import resolve_output_path, resolve_purchase_identity, write_purchase_workbook
from .runtime import run_purchase_2b_v2_pure
from .amendment_matching import final_rows_for_matching
from .conservation import validate_two_b_coverage


@dataclass(frozen=True)
class PurchaseRecoV2RunResult:
    out_path: Path | None = None
    algo_result: object | None = None
    workbook_payload: PurchaseRecoWorkbookPayload | None = None
    missing_period_plan: MissingPeriodDownloadPlan | None = None
    counts_by_status: dict[str, int] = field(default_factory=dict)
    source_desc: str = ""


def reconcile_purchase_2b_v2(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: list[str],
    purchase_register_xlsx: Path | None = None,
    purchase_register_df: pd.DataFrame | None = None,
    out_dir: Path | None = None,
    progress_callback: Callable[[str], None] | None = None,
    source_mode: str = "auto",
    allow_missing_periods: bool = False,
    algo_config: Mapping[str, object] | None = None,
    match_tolerance: float = 0.05,
    taxable_tolerance: float = 5.0,
    date_tolerance_days: int = 0,
    fuzzy_threshold: float = 0.90,
    strip_leading_zeros: bool = True,
    party_name_source: str = "books",
) -> PurchaseRecoV2RunResult:
    _report(progress_callback, "2B Purchase Reco V2: Preparing purchase data...")
    if purchase_register_df is not None:
        purchase_df = prepare_purchase_dataframe(purchase_register_df)
    elif purchase_register_xlsx is not None:
        purchase_df = load_purchase_dataframe(purchase_register_xlsx)
    else:
        raise ValueError("Purchase register: provide purchase_register_xlsx or purchase_register_df")

    _report(progress_callback, "2B Purchase Reco V2: Resolving 2B source rows...")
    source_desc = ""
    try:
        two_b_rows, source_desc = collect_gstr2b_conso_rows(
            base_dir=Path(base_dir),
            gstin_folder=gstin_folder,
            periods=list(periods),
            progress_callback=progress_callback,
            source_mode=_normalize_source_mode(source_mode),
            allow_missing_periods=False,
            return_source=True,
            preserve_document_identity=True,
        )
    except MissingTwoBDataError as exc:
        plan = build_missing_period_download_plan(
            selected_periods=periods,
            period_has_source={period: period not in exc.missing_periods for period in periods},
            payload_label="GSTR2B JSON",
            return_label="GSTR2B",
        )
        if not allow_missing_periods:
            return PurchaseRecoV2RunResult(missing_period_plan=plan, source_desc=_normalize_source_mode(source_mode))
        two_b_rows, source_desc = collect_gstr2b_conso_rows(
            base_dir=Path(base_dir),
            gstin_folder=gstin_folder,
            periods=list(periods),
            progress_callback=progress_callback,
            source_mode=_normalize_source_mode(source_mode),
            allow_missing_periods=True,
            return_source=True,
            preserve_document_identity=True,
        )

    if purchase_df.empty:
        raise ValueError("Purchase Register: No rows found")
    if not two_b_rows:
        raise ValueError("2B_Conso: No rows found")
    amendments = final_rows_for_matching(two_b_rows, searched_periods=periods, export_amendment_fields=True, check_supplier_gstin=True)
    validate_two_b_coverage(len(two_b_rows), amendments)
    pure_result = run_purchase_2b_v2_pure(
        purchase_df=purchase_df,
        two_b_rows=amendments.match_rows,
        amendment_audit_rows=amendments.amendment_audit_rows,
        periods=list(periods),
        progress_callback=progress_callback,
        source_description=source_desc,
        algo_config=algo_config,
        match_tolerance=match_tolerance,
        taxable_tolerance=taxable_tolerance,
        date_tolerance_days=date_tolerance_days,
        fuzzy_threshold=fuzzy_threshold,
        strip_leading_zeros=strip_leading_zeros,
        party_name_source=party_name_source,
    )
    identity = resolve_purchase_identity(Path(base_dir), gstin_folder)
    out_path = resolve_output_path(base_dir=Path(base_dir), gstin_folder=gstin_folder, periods=list(periods), out_dir=out_dir, identity=identity)
    write_purchase_workbook(
        payload=pure_result.workbook_payload, out_path=out_path, progress_callback=progress_callback,
        export_metadata=dict(base_dir=base_dir, folder=gstin_folder, periods=periods), purchase_identity=identity,
    )
    return PurchaseRecoV2RunResult(
        out_path=out_path,
        algo_result=pure_result.algo_result,
        workbook_payload=pure_result.workbook_payload,
        counts_by_status=dict(pure_result.counts_by_status),
        source_desc=pure_result.source_description,
    )


def _normalize_source_mode(source_mode: str) -> str:
    value = str(source_mode or "auto").strip().lower()
    if value in {"auto", "ask"}:
        return "ask"
    if value in {"db", "duckdb", "database"}:
        return "filesystem"
    if value in {"filesystem", "json", "fs"}:
        return "filesystem"
    return "ask"


def _report(progress_callback: Optional[Callable[[str], None]], message: str) -> None:
    if progress_callback:
        progress_callback(message)


def _first_period(periods: list[str]) -> str:
    return str(periods[0]) if periods else ""


__all__ = ["PurchaseRecoV2RunResult", "reconcile_purchase_2b_v2"]
