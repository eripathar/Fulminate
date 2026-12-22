from __future__ import annotations

from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path
from typing import Callable, Optional

from Application.path_layout import recos_dir
from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.reco.gstr1_ewb_einv.models import (
    GSTR1EwbEInvRecoRunResult,
    MissingRecoSourcesError,
    RecoInputError,
    RecoOutput,
    ResolvedRecoSources,
)
from Application.processing.reco.gstr1_ewb_einv.pipeline import (
    reconcile_g1_ewb_einv,
    resolve_reco_sources,
)
from Application.processing.reco.gstr1_ewb_einv.sources import load_all


@raw_file_run
def reconcile_gstr1_ewb_einv_from_downloads(
    *,
    base_dir: Path,
    gstin_folder: str,
    fy: str,
    ewb_paths: list[Path] | None = None,
    einv_paths: list[Path] | None = None,
    allow_partial_sources: bool = False,
    include_cancelled_einv: bool = True,
    hide_zero_tax_cols: bool = False,
    date_tolerance_days: int = 7,
    taxable_tolerance: float = 1.0,
    fuzzy_threshold: float = 0.85,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> GSTR1EwbEInvRecoRunResult:
    """Compatibility facade with monkeypatchable loader and export dependencies."""
    from Application.processing.exporters.gstr1_ewb_einv.workbook import (
        build_workbook,
        resolve_output_path,
    )

    base_dir = Path(base_dir)
    resolved_sources = resolve_reco_sources(base_dir, gstin_folder, fy, ewb_paths=ewb_paths, einv_paths=einv_paths)
    if resolved_sources.missing_sources and not allow_partial_sources:
        raise MissingRecoSourcesError(resolved_sources)

    periods = get_fy_periods(fy)
    g1_source = resolved_sources.g1_source if resolved_sources.g1_source is not None else []

    loaded = load_all(
        g1_source=g1_source,
        ewb_source=resolved_sources.ewb_source,
        einv_source=resolved_sources.einv_source,
        periods=periods,
        include_cancelled_einv=include_cancelled_einv,
        progress_callback=progress_callback,
    )
    reco = reconcile_g1_ewb_einv(
        loaded,
        date_tolerance_days=date_tolerance_days,
        taxable_tolerance=taxable_tolerance,
        fuzzy_threshold=fuzzy_threshold,
        progress_callback=progress_callback,
    )

    out_dir = recos_dir(base_dir, gstin_folder)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = resolve_output_path(out_dir, gstin_folder, periods)
    build_workbook(
        reco,
        out_path,
        progress_callback=progress_callback,
        hide_zero_tax_cols=hide_zero_tax_cols,
        export_metadata=dict(base_dir=base_dir, folder=gstin_folder, periods=periods),
    )
    return GSTR1EwbEInvRecoRunResult(
        out_path=out_path,
        reco=reco,
        present_sources=resolved_sources.present_sources,
        missing_sources=resolved_sources.missing_sources,
    )


__all__ = [
    "RecoOutput",
    "ResolvedRecoSources",
    "MissingRecoSourcesError",
    "RecoInputError",
    "GSTR1EwbEInvRecoRunResult",
    "load_all",
    "reconcile_g1_ewb_einv",
    "resolve_reco_sources",
    "reconcile_gstr1_ewb_einv_from_downloads",
]
