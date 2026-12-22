"""Three-way reconciliation (work in progress).

This separate engine is intended to compare GSTR-1, E-Way Bills, and
E-Invoices. The current app does not call it.
TODO: Complete and verify the three-way reconciliation before use.
"""

from __future__ import annotations



from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path

from typing import Callable, Dict, List, Optional, Set, Union



import pandas as pd



from Application.path_layout import raw_return_type_dir, recos_dir

from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.reco.shared import (
    STATUS_EWB_NA,
    STATUS_EWB_MISSING,
    STATUS_EWB_BELOW_THRESHOLD,
    STATUS_EWB_VOLUNTARY,
    STATUS_IN_EINV_ONLY,
    STATUS_IN_EWB_ONLY,
    STATUS_IN_G1_ONLY,
    STATUS_MATCH,
    STATUS_ORDER,
    to_text,
)
from Application.processing.reco.gstr1_ewb_einv.sources import LoadedData, load_all


from .matching import _match_hsn_section, _match_invoice_section

from .models import (

    GSTR1EwbEInvRecoRunResult,

    MissingRecoSourcesError,

    RecoOutput,

    ResolvedRecoSources,

    _SOURCE_EINV,

    _SOURCE_EWB,

    _SOURCE_G1,

)

from .rules import (

    _B2B_SECTIONS,

    _CDN_SECTIONS,

    _DATE_TOLERANCE_DAYS,

    _EXP_SECTIONS,

    _FUZZY_THRESHOLD,

    _HSN_SECTIONS,

    _EWB_TAXABLE_TOLERANCE,

    _build_reco_row,

)



def reconcile_g1_ewb_einv(

    data: LoadedData,

    *,

    date_tolerance_days: int = _DATE_TOLERANCE_DAYS,

    taxable_tolerance: float = _EWB_TAXABLE_TOLERANCE,

    fuzzy_threshold: float = _FUZZY_THRESHOLD,

    progress_callback: Optional[Callable[[str], None]] = None,

) -> RecoOutput:

    """Reconcile GSTR-1 against EWB and E-Invoice.



    Args:

        data:                  LoadedData from gstr1_ewb_einv_loaders.load_all()

        date_tolerance_days:   Days tolerance for EWB date match (default 0 = strict)

        taxable_tolerance:     Rs. tolerance for taxable value comparison (default Rs. 1)

        fuzzy_threshold:       SequenceMatcher threshold for fuzzy match (default 0.90)

        progress_callback:     Optional callable for progress reporting



    Returns:

        RecoOutput containing all sheets' data. Pass to gstr1_ewb_einv_export.build_workbook().

    """

    def _report(msg: str) -> None:

        if progress_callback:

            progress_callback(msg)



    _report(

        f"Reco: G1={len(data.g1_rows)} | EWB={len(data.ewb_rows)} | EInv={len(data.einv_rows)}"

    )



    # ── Build DataFrames for vectorised filtering ────────────────────────────

    ewb_df  = pd.DataFrame(data.ewb_rows)  if data.ewb_rows  else pd.DataFrame()

    einv_df = pd.DataFrame(data.einv_rows) if data.einv_rows else pd.DataFrame()



    # Set index to _row_id for stable loc[] access

    if not ewb_df.empty and "_row_id" in ewb_df.columns:

        ewb_df = ewb_df.set_index("_row_id")

    if not einv_df.empty and "_row_id" in einv_df.columns:

        einv_df = einv_df.set_index("_row_id")



    # Unmatched sets — consumed greedily per match step

    unmatched_ewb:  Set[int] = set(ewb_df.index.tolist())  if not ewb_df.empty  else set()

    unmatched_einv: Set[int] = set(einv_df.index.tolist()) if not einv_df.empty else set()



    # ── Partition G1 rows by section family ──────────────────────────────────

    g1_b2b:  List[dict] = []

    g1_cdn:  List[dict] = []

    g1_exp:  List[dict] = []

    g1_hsn:  List[dict] = []

    g1_na:   List[dict] = []   # AT, B2CS, NIL, DOC — EWB N/A



    # EWB rows by section (for matching EWB-to-EWB via section)

    ewb_b2b_idx:  List[int] = []

    ewb_cdn_idx:  List[int] = []

    ewb_exp_idx:  List[int] = []

    ewb_hsn_rows: List[dict] = []



    for row in data.g1_rows:

        sec = to_text(row.get("section", "")).upper()

        if sec in _B2B_SECTIONS:

            g1_b2b.append(row)

        elif sec in _CDN_SECTIONS:

            g1_cdn.append(row)

        elif sec in _EXP_SECTIONS:

            g1_exp.append(row)

        elif sec in _HSN_SECTIONS:

            g1_hsn.append(row)

        else:

            g1_na.append(row)



    # EWB section partition (for per-section EWB DataFrames)

    if not ewb_df.empty:

        for idx, ewb_row in ewb_df.iterrows():

            sec = to_text(ewb_row.get("section", "")).upper()

            if sec in _B2B_SECTIONS or sec == "B2B":

                ewb_b2b_idx.append(int(idx))

            elif sec in _CDN_SECTIONS:

                ewb_cdn_idx.append(int(idx))

            elif sec in _EXP_SECTIONS:

                ewb_exp_idx.append(int(idx))

            elif sec in _HSN_SECTIONS:

                ewb_hsn_rows.append(dict(ewb_row))



    # EInv has B2B, CDNR, EXP sections — EInv DataFrame is shared (filter inside)

    # For EInv HSN

    einv_hsn_rows: List[dict] = []

    if not einv_df.empty:

        for _, einv_row in einv_df.iterrows():

            sec = to_text(einv_row.get("section", "")).upper()

            if "HSN" in sec:

                einv_hsn_rows.append(dict(einv_row))



    full_reco_rows: List[dict] = []



    # ── B2B / B2BA ─────────────────────────────────────────────────────────

    _report(f"Reco: Matching B2B/B2BA ({len(g1_b2b)} G1 rows)...")

    ewb_b2b_df  = ewb_df.loc[ewb_b2b_idx]  if ewb_b2b_idx  and not ewb_df.empty  else pd.DataFrame()

    # EInv B2B: filter einv_df to B2B/B2BA sections

    einv_b2b_df = einv_df[

        einv_df["section"].astype(str).str.upper().isin({"B2B", "B2BA", "SEZ", "DE"})

    ] if not einv_df.empty else pd.DataFrame()



    full_reco_rows.extend(_match_invoice_section(

        g1_b2b, ewb_b2b_df, einv_b2b_df,

        unmatched_ewb=unmatched_ewb,

        unmatched_einv=unmatched_einv,

        section_family="B2B",

        date_tolerance_days=date_tolerance_days,

        taxable_tolerance=taxable_tolerance,

        fuzzy_threshold=fuzzy_threshold,

    ))



    # ── CDNR / CDNRA / CDNUR / CDNURA ──────────────────────────────────────

    _report(f"Reco: Matching CDN sections ({len(g1_cdn)} G1 rows)...")

    ewb_cdn_df  = ewb_df.loc[ewb_cdn_idx]  if ewb_cdn_idx  and not ewb_df.empty  else pd.DataFrame()

    einv_cdn_df = einv_df[

        einv_df["section"].astype(str).str.upper().isin({"CDNR", "CDNRA", "CDNUR", "CDNURA"})

    ] if not einv_df.empty else pd.DataFrame()



    full_reco_rows.extend(_match_invoice_section(

        g1_cdn, ewb_cdn_df, einv_cdn_df,

        unmatched_ewb=unmatched_ewb,

        unmatched_einv=unmatched_einv,

        section_family="CDN",

        date_tolerance_days=date_tolerance_days,

        taxable_tolerance=taxable_tolerance,

        fuzzy_threshold=fuzzy_threshold,

    ))



    # ── EXP / EXPA ─────────────────────────────────────────────────────────

    _report(f"Reco: Matching EXP/EXPA ({len(g1_exp)} G1 rows)...")

    ewb_exp_df  = ewb_df.loc[ewb_exp_idx]  if ewb_exp_idx  and not ewb_df.empty  else pd.DataFrame()

    einv_exp_df = einv_df[

        einv_df["section"].astype(str).str.upper().isin({"EXP", "EXPA"})

    ] if not einv_df.empty else pd.DataFrame()



    full_reco_rows.extend(_match_invoice_section(

        g1_exp, ewb_exp_df, einv_exp_df,

        unmatched_ewb=unmatched_ewb,

        unmatched_einv=unmatched_einv,

        section_family="EXP",

        date_tolerance_days=date_tolerance_days,

        taxable_tolerance=taxable_tolerance,

        fuzzy_threshold=fuzzy_threshold,

    ))



    # ── EWB N/A sections (AT, B2CS, NIL, DOC) ──────────────────────────────

    _report(f"Reco: Processing EWB N/A sections ({len(g1_na)} G1 rows)...")

    for g1_row in g1_na:

        full_reco_rows.append(_build_reco_row(

            g1=g1_row,

            ewb=None,

            einv=None,

            ewb_status=STATUS_EWB_NA,

            einv_status_reco="einv_na",

            overall_status=STATUS_MATCH,  # N/A rows are always "ok"

            match_step="",

            ewb_threshold_label="EWB N/A",

            ewb_threshold_value=0,

            notes="",

        ))



    # ── HSN aggregate reco ──────────────────────────────────────────────────

    _report("Reco: Matching HSN aggregate...")

    hsn_reco_rows = _match_hsn_section(g1_hsn, ewb_hsn_rows, einv_hsn_rows)



    # ── EWB orphans (EWB rows not matched to any G1) ─────────────────────────

    _report(f"Reco: Collecting EWB orphan rows ({len(unmatched_ewb)} unmatched)...")

    for ewb_idx in sorted(unmatched_ewb):

        ewb_row = dict(ewb_df.loc[ewb_idx])

        full_reco_rows.append(_build_reco_row(

            g1=None,

            ewb=ewb_row,

            einv=None,

            ewb_status=STATUS_IN_EWB_ONLY,

            einv_status_reco="",

            overall_status=STATUS_IN_EWB_ONLY,

            match_step="",

            ewb_threshold_label="",

            ewb_threshold_value=0,

            notes="EWB present in portal but no matching G1 row",

        ))



    # ── EInv orphans (EInv rows not matched to any G1) ───────────────────────

    _report(f"Reco: Collecting E-Invoice orphan rows ({len(unmatched_einv)} unmatched)...")

    for einv_idx in sorted(unmatched_einv):

        einv_row = dict(einv_df.loc[einv_idx])

        # Skip HSN rows — they are handled separately in hsn_reco

        if "HSN" in to_text(einv_row.get("section", "")).upper():

            continue

        full_reco_rows.append(_build_reco_row(

            g1=None,

            ewb=None,

            einv=einv_row,

            ewb_status=STATUS_EWB_NA,

            einv_status_reco=STATUS_IN_EINV_ONLY,

            overall_status=STATUS_IN_EINV_ONLY,

            match_step="",

            ewb_threshold_label="",

            ewb_threshold_value=0,

            notes="E-Invoice present on portal but no matching G1 row",

        ))



    # ── Sort full_reco by (status_rank, section, G1 date) ───────────────────

    def _status_rank(s: object) -> int:

        try:

            return STATUS_ORDER.index(str(s))

        except Exception:

            return 999



    full_reco_rows.sort(key=lambda r: (

        _status_rank(r.get("Status", "")),

        r.get("Section", ""),

        r.get("G1 Inv Dt", "") or "",

    ))



    # ── Count by status ───────────────────────────────────────────────────────

    # Two separate counters:

    #   counts_by_status  → keyed on the top-level "Status" column (for Summary sheet)

    #   ewb_counts        → keyed on "EWB Status" (for EWB-specific summary rows)

    counts_by_status: Dict[str, int] = {s: 0 for s in STATUS_ORDER}

    ewb_counts: Dict[str, int] = {}

    for r in full_reco_rows:

        s  = str(r.get("Status", ""))

        es = str(r.get("EWB Status", ""))

        counts_by_status[s] = counts_by_status.get(s, 0) + 1

        ewb_counts[es] = ewb_counts.get(es, 0) + 1



    # ── Summary counters (use EWB Status for EWB-specific counts) ────────────

    matched_count          = counts_by_status.get(STATUS_MATCH, 0)

    ewb_missing_count      = ewb_counts.get(STATUS_EWB_MISSING, 0)

    ewb_below_threshold    = ewb_counts.get(STATUS_EWB_BELOW_THRESHOLD, 0)

    ewb_voluntary_count    = ewb_counts.get(STATUS_EWB_VOLUNTARY, 0)

    g1_only_count          = counts_by_status.get(STATUS_IN_G1_ONLY, 0)

    ewb_only_count         = counts_by_status.get(STATUS_IN_EWB_ONLY, 0)

    einv_only_count        = counts_by_status.get(STATUS_IN_EINV_ONLY, 0)

    _report(

        f"Reco complete | matched={matched_count} | ewb_missing={ewb_missing_count} | "

        f"ewb_below_threshold={ewb_below_threshold} | ewb_voluntary={ewb_voluntary_count} | "

        f"ewb_only={ewb_only_count} | einv_only={einv_only_count}"

    )



    return RecoOutput(

        full_reco_rows=full_reco_rows,

        g1_raw_rows=data.g1_rows,

        ewb_raw_rows=data.ewb_rows,

        einv_raw_rows=data.einv_rows,

        hsn_reco_rows=hsn_reco_rows,

        counts_by_status=counts_by_status,

        g1_count=len(data.g1_rows),

        ewb_count=len(data.ewb_rows),

        einv_count=len(data.einv_rows),

        matched_count=matched_count,

        ewb_missing_count=ewb_missing_count,

        ewb_below_threshold_count=ewb_below_threshold,

        ewb_voluntary_count=ewb_voluntary_count,

        g1_only_count=g1_only_count,

        ewb_only_count=ewb_only_count,

        einv_only_count=einv_only_count,

    )





def _resolve_source_dir(base_dir: Path, gstin_folder: str, fy: str, return_type: str, chosen_paths=None):
    from .saved_source_choices import resolve_saved_source
    return resolve_saved_source(base_dir, gstin_folder, fy, return_type, chosen_paths)






@raw_file_run
def resolve_reco_sources(

    base_dir: Path,

    gstin_folder: str,

    fy: str,

    *, ewb_paths: list[Path] | None = None, einv_paths: list[Path] | None = None,

) -> ResolvedRecoSources:

    """Resolve standard download-folder sources for the 3-way reconciliation."""



    resolved: Dict[str, Optional[Path]] = {

        _SOURCE_G1: _resolve_source_dir(base_dir, gstin_folder, fy, _SOURCE_G1),

        _SOURCE_EWB: _resolve_source_dir(base_dir, gstin_folder, fy, _SOURCE_EWB, ewb_paths),

        _SOURCE_EINV: _resolve_source_dir(base_dir, gstin_folder, fy, _SOURCE_EINV, einv_paths),

    }

    present_sources = tuple(name for name, path in resolved.items() if path is not None)

    missing_sources = tuple(name for name, path in resolved.items() if path is None)

    return ResolvedRecoSources(

        g1_source=resolved[_SOURCE_G1],

        ewb_source=resolved[_SOURCE_EWB],

        einv_source=resolved[_SOURCE_EINV],

        present_sources=present_sources,

        missing_sources=missing_sources,

    )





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

    date_tolerance_days: int = _DATE_TOLERANCE_DAYS,

    taxable_tolerance: float = _EWB_TAXABLE_TOLERANCE,

    fuzzy_threshold: float = _FUZZY_THRESHOLD,

    progress_callback: Optional[Callable[[str], None]] = None,

) -> GSTR1EwbEInvRecoRunResult:

    """Resolve standard sources, run reconciliation, and write the workbook."""



    from Application.processing.exporters.gstr1_ewb_einv.workbook import build_workbook, resolve_output_path


    def _report(msg: str) -> None:

        if progress_callback:

            progress_callback(msg)



    base_dir = Path(base_dir)

    resolved_sources = resolve_reco_sources(base_dir, gstin_folder, fy, ewb_paths=ewb_paths, einv_paths=einv_paths)

    if resolved_sources.missing_sources and not allow_partial_sources:

        raise MissingRecoSourcesError(resolved_sources)



    periods = get_fy_periods(fy)

    g1_source: Union[Path, str, bytes, List[dict]]

    g1_source = resolved_sources.g1_source if resolved_sources.g1_source is not None else []

    ewb_source = resolved_sources.ewb_source

    einv_source = resolved_sources.einv_source



    if resolved_sources.missing_sources:

        _report(

            "Reco: proceeding with partial sources | present="

            f"{', '.join(resolved_sources.present_sources) or 'none'} | missing="

            f"{', '.join(resolved_sources.missing_sources)}"

        )



    data = load_all(

        g1_source=g1_source,

        ewb_source=ewb_source,

        einv_source=einv_source,

        periods=periods,

        include_cancelled_einv=include_cancelled_einv,

        progress_callback=progress_callback,

    )

    reco = reconcile_g1_ewb_einv(

        data,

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

