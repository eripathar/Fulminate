"""Strict request, row, and result contracts for the v2 reco engine."""

from __future__ import annotations

from datetime import date
from typing import Callable, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .defaults import (
    DEFAULT_EXACT_SCORE,
    DEFAULT_DATE_EXACT_TOL_DAYS,
    DEFAULT_DATE_PROBABLE_TOL_DAYS,
    DEFAULT_DATE_STRONG_TOL_DAYS,
    DEFAULT_DATE_TOLERANCE_DAYS,
    DEFAULT_FUZZY_INV_THRESHOLD,
    DEFAULT_INV_VALUE_EXACT_TOL,
    DEFAULT_INV_VALUE_PROBABLE_TOL,
    DEFAULT_INV_VALUE_STRONG_TOL,
    DEFAULT_NAME_SIM_HIGH,
    DEFAULT_NAME_SIM_LOW,
    DEFAULT_STRONG_SCORE,
    DEFAULT_SECOND_PASS_USE_MISMATCH,
    DEFAULT_SECOND_PASS_USE_PROBABLE,
    DEFAULT_SHORT_INV_MAX_LEN,
    DEFAULT_PROBABLE_SCORE,
    DEFAULT_TAX_AMOUNT_TOL,
    DEFAULT_TAXABLE_EXACT_TOL,
    DEFAULT_TAXABLE_PROBABLE_TOL,
    DEFAULT_TAXABLE_STRONG_TOL,
    DEFAULT_TAX_EXACT_TOL,
    DEFAULT_TAX_PROBABLE_TOL,
    DEFAULT_TAX_STRONG_TOL,
    DEFAULT_TWO_PASS_MIN_SCORE_DELTA,
    DEFAULT_VALUE_TIER_LARGE_MIN,
    DEFAULT_VALUE_TIER_LARGE_PCT_TOL,
    DEFAULT_VALUE_TIER_MID_PCT_TOL,
    DEFAULT_VALUE_TIER_SMALL_ABS_TOL,
    DEFAULT_VALUE_TIER_SMALL_MAX,
    DEFAULT_VALUE_TIER_SMALL_PCT_TOL,
    DOC_TYPES,
    ROLES,
    TIERS,
)


class InputContractError(ValueError):
    """Raised when the caller violates the reconciliation input contract."""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True, strict=True)


class Signal(StrictModel):
    name: str
    weight: float
    detail: str = ""


class TraceToken(StrictModel):
    bucket: Literal["exact", "within_tolerance", "beyond_tolerance"]
    code: str
    display_text: str
    anchor_detail: str = ""
    candidate_detail: str = ""
    style_key: Literal["normal", "warning"] = "normal"


class TraceBuckets(StrictModel):
    exact: List[TraceToken] = Field(default_factory=list)
    within_tolerance: List[TraceToken] = Field(default_factory=list)
    beyond_tolerance: List[TraceToken] = Field(default_factory=list)


class MatchScore(StrictModel):
    total: float
    signals: List[Signal] = Field(default_factory=list)
    tier: str
    trace_buckets: TraceBuckets = Field(default_factory=TraceBuckets)
    tier_cap_reasons: List[str] = Field(default_factory=list)
    match_trace: str = ""
    match_trace_text: str = ""
    first_pass_band: str = ""
    invoice_marker_band: str = ""
    invoice_match_basis: str = ""
    inv_value_marker_band: str = ""
    taxable_marker_band: str = ""
    tax_marker_band: str = ""
    date_marker_band: str = ""

    @model_validator(mode="after")
    def _validate_tier(self) -> "MatchScore":
        if self.tier not in TIERS:
            raise ValueError(f"Unknown tier: {self.tier}")
        return self


class DatasetMatchDetail(StrictModel):
    dataset_id: str
    row_id: str
    row: "RecoRow"
    score: float
    tier: str
    tier_cap_reasons: List[str] = Field(default_factory=list)
    match_step: str
    trace_buckets: TraceBuckets = Field(default_factory=TraceBuckets)
    match_trace: str
    match_trace_text: str
    signals: List[Signal] = Field(default_factory=list)
    first_pass_band: str = ""
    invoice_marker_band: str = ""
    invoice_match_basis: str = ""
    inv_value_marker_band: str = ""
    taxable_marker_band: str = ""
    tax_marker_band: str = ""
    date_marker_band: str = ""


class RecoRow(StrictModel):
    row_id: str
    gstin: str
    invoice_no_raw: str
    invoice_no_norm: str
    invoice_date: Optional[date]
    doc_type: str
    original_inv_ref: str
    taxable_value: float
    igst: float
    cgst: float
    sgst: float
    cess: float
    supply_type: str
    irn: str = ""
    ewb_no: str = ""
    supplier_name: str = ""
    ims_status: str = ""
    invoice_no_was_date_artifact: bool = False
    feedback_id: str = ""
    combined_tax_override: Optional[float] = None
    declared_invoice_value: float | None = None
    invoice_value_provenance: Literal["supplied", "review_computed", "absent"] | None = None
    unresolved_supplier_gstin: bool = Field(default=False, exclude=True)

    @model_validator(mode="after")
    def _validate_row(self) -> "RecoRow":
        if self.doc_type not in DOC_TYPES:
            raise ValueError(f"Unknown doc_type: {self.doc_type}")
        if self.supply_type not in {"interstate", "intrastate", "unknown"}:
            raise ValueError(f"Unknown supply_type: {self.supply_type}")
        if not self.row_id:
            raise ValueError("row_id is required")
        return self

    @property
    def total_tax(self) -> float:
        return self.combined_tax_override if self.combined_tax_override is not None else self.igst + self.cgst + self.sgst + self.cess

    @property
    def invoice_value_total(self) -> float:
        return self.taxable_value + self.total_tax


class RecoDataset(StrictModel):
    dataset_id: str
    rows: List[RecoRow]
    role: str = "auto"
    period: str = ""

    @model_validator(mode="after")
    def _validate_dataset(self) -> "RecoDataset":
        if self.role not in ROLES:
            raise ValueError(f"Unknown role: {self.role}")
        if not self.dataset_id:
            raise ValueError("dataset_id is required")
        return self


class RecoConfig(StrictModel):
    tax_head_mismatch_cutoff: Optional[float] = Field(default=None, ge=0)
    anchor_dataset_id: Optional[str] = None
    enable_two_pass: bool = False
    exact_score: float = DEFAULT_EXACT_SCORE
    strong_score: float = DEFAULT_STRONG_SCORE
    probable_score: float = DEFAULT_PROBABLE_SCORE
    inv_value_exact_tol: float = DEFAULT_INV_VALUE_EXACT_TOL
    inv_value_strong_tol: float = DEFAULT_INV_VALUE_STRONG_TOL
    inv_value_probable_tol: float = DEFAULT_INV_VALUE_PROBABLE_TOL
    taxable_exact_tol: float = DEFAULT_TAXABLE_EXACT_TOL
    taxable_strong_tol: float = DEFAULT_TAXABLE_STRONG_TOL
    taxable_probable_tol: float = DEFAULT_TAXABLE_PROBABLE_TOL
    tax_exact_tol: float = DEFAULT_TAX_EXACT_TOL
    tax_strong_tol: float = DEFAULT_TAX_STRONG_TOL
    tax_probable_tol: float = DEFAULT_TAX_PROBABLE_TOL
    date_exact_tol_days: int = DEFAULT_DATE_EXACT_TOL_DAYS
    date_strong_tol_days: int = DEFAULT_DATE_STRONG_TOL_DAYS
    date_probable_tol_days: int = DEFAULT_DATE_PROBABLE_TOL_DAYS
    second_pass_use_probable: bool = DEFAULT_SECOND_PASS_USE_PROBABLE
    second_pass_use_mismatch: bool = DEFAULT_SECOND_PASS_USE_MISMATCH
    # Deprecated due to tiered invoice-value tolerance complications. Retained for stored settings compatibility.
    value_tier_small_max: float = DEFAULT_VALUE_TIER_SMALL_MAX
    value_tier_large_min: float = DEFAULT_VALUE_TIER_LARGE_MIN
    value_tier_small_abs_tol: float = DEFAULT_VALUE_TIER_SMALL_ABS_TOL
    value_tier_small_pct_tol: float = DEFAULT_VALUE_TIER_SMALL_PCT_TOL
    value_tier_mid_pct_tol: float = DEFAULT_VALUE_TIER_MID_PCT_TOL
    value_tier_large_pct_tol: float = DEFAULT_VALUE_TIER_LARGE_PCT_TOL
    tax_amount_tol: float = DEFAULT_TAX_AMOUNT_TOL
    date_tolerance_days: int = DEFAULT_DATE_TOLERANCE_DAYS
    import_date_tolerance_days: int = 30
    strip_leading_zeros: bool = True
    strip_fy_suffix: bool = True
    name_sim_high: float = DEFAULT_NAME_SIM_HIGH
    name_sim_low: float = DEFAULT_NAME_SIM_LOW
    # None preserves the historical global missing-GSTIN candidate search for
    # callers outside the Purchase/Random workflows.
    supplier_bucket_threshold: Optional[float] = None
    stage_b_pair_limit: Optional[int] = None
    fuzzy_inv_threshold: float = DEFAULT_FUZZY_INV_THRESHOLD
    short_inv_max_len: int = DEFAULT_SHORT_INV_MAX_LEN
    two_pass_min_score_delta: float = DEFAULT_TWO_PASS_MIN_SCORE_DELTA
    enable_orphan_clustering: bool = True
    ewb_threshold_fn: Optional[Callable[["RecoRow"], object]] = None

    @model_validator(mode="after")
    def _validate_thresholds(self) -> "RecoConfig":
        if self.exact_score < self.strong_score:
            raise ValueError("exact_score must be >= strong_score")
        if self.strong_score < self.probable_score:
            raise ValueError("strong_score must be >= probable_score")
        if self.inv_value_exact_tol > self.inv_value_strong_tol or self.inv_value_strong_tol > self.inv_value_probable_tol:
            raise ValueError("invoice value tolerances must be exact <= strong <= probable")
        if self.taxable_exact_tol > self.taxable_strong_tol or self.taxable_strong_tol > self.taxable_probable_tol:
            raise ValueError("taxable tolerances must be exact <= strong <= probable")
        if self.tax_exact_tol > self.tax_strong_tol or self.tax_strong_tol > self.tax_probable_tol:
            raise ValueError("tax tolerances must be exact <= strong <= probable")
        if self.date_exact_tol_days > self.date_strong_tol_days or self.date_strong_tol_days > self.date_probable_tol_days:
            raise ValueError("date tolerances must be exact <= strong <= probable")
        if self.import_date_tolerance_days < 0:
            raise ValueError("import_date_tolerance_days must be non-negative")
        if self.supplier_bucket_threshold is not None and not 0.0 <= self.supplier_bucket_threshold <= 1.0:
            raise ValueError("supplier_bucket_threshold must be between 0 and 1")
        if self.stage_b_pair_limit is not None and self.stage_b_pair_limit < 1:
            raise ValueError("stage_b_pair_limit must be positive")
        return self


class ReconcileRequest(StrictModel):
    datasets: List[RecoDataset]
    config: RecoConfig = Field(default_factory=RecoConfig)


class MatchedPair(StrictModel):
    pair_id: str
    anchor_dataset_id: str
    anchor_row_id: str
    anchor_row: RecoRow
    satellite_rows: Dict[str, str] = Field(default_factory=dict)
    satellite_row_payloads: Dict[str, RecoRow] = Field(default_factory=dict)
    presence_flags: Dict[str, bool] = Field(default_factory=dict)
    dataset_matches: Dict[str, DatasetMatchDetail] = Field(default_factory=dict)
    score: float
    tier: str
    tier_cap_reasons: List[str] = Field(default_factory=list)
    match_step: str
    trace_buckets: TraceBuckets = Field(default_factory=TraceBuckets)
    match_trace: str
    match_trace_text: str
    feedback_id: str = ""


class UnmatchedRow(StrictModel):
    dataset_id: str
    row_id: str
    row: RecoRow
    best_score: float = 0.0
    best_candidate_id: str = ""
    feedback_id: str = ""


class OrphanCluster(StrictModel):
    cluster_id: str
    invoice_no_norm: str
    members: Dict[str, str] = Field(default_factory=dict)
    member_rows: Dict[str, RecoRow] = Field(default_factory=dict)
    best_pair_score: float
    trace_buckets: TraceBuckets = Field(default_factory=TraceBuckets)
    match_trace: str
    match_trace_text: str
    note: str
    feedback_id: str = ""


class DatasetCounts(StrictModel):
    total: int
    matched: int
    unmatched: int


class RecoCounts(StrictModel):
    by_tier: Dict[str, int] = Field(default_factory=dict)
    by_step: Dict[str, int] = Field(default_factory=dict)
    by_dataset: Dict[str, DatasetCounts] = Field(default_factory=dict)
    orphan_clustered: int = 0


class RecoMeta(StrictModel):
    run_id: str
    anchor_dataset_id: str
    anchor_was_autoselected: bool
    datasets_in_run: List[str] = Field(default_factory=list)
    config_snapshot: RecoConfig
    two_pass_enabled: bool = False
    two_pass_reranked: int = 0
    orphan_clustering_ran: bool = False


class ReconcileResult(StrictModel):
    matched_pairs: List[MatchedPair] = Field(default_factory=list)
    unmatched: Dict[str, List[UnmatchedRow]] = Field(default_factory=dict)
    orphan_clusters: List[OrphanCluster] = Field(default_factory=list)
    meta: RecoMeta
    counts: RecoCounts
