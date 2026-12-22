"""Typed contracts for the additive processing service boundary."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Generic, List, Optional, TypeVar

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from .enums import SourceType, StageEnum, StatusEnum
from .models import ExecutionMode, FileRecord, ParseMetadata, RunCard

T = TypeVar("T")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)


class ArtifactRef(_StrictModel):
    ref_id: str
    kind: str
    label: str
    path: Optional[Path] = None
    locator: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _ensure_reference_target(self) -> "ArtifactRef":
        if self.path is None and not self.locator:
            raise ValueError("ArtifactRef requires either path or locator")
        return self


class ServiceResult(_StrictModel, Generic[T]):
    stage: StageEnum
    status: StatusEnum
    data: Optional[T] = None
    run_card: Optional[RunCard] = None
    message: str = ""
    reason_codes: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    diagnostics: List[Dict[str, Any]] = Field(default_factory=list)
    artifacts: List[ArtifactRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_status_payload(self) -> "ServiceResult[T]":
        if self.status == StatusEnum.FAILED and not (self.reason_codes or self.errors or self.message):
            raise ValueError("FAILED ServiceResult requires reason_codes, errors, or message")
        if self.status == StatusEnum.SUCCESS and self.data is None and not self.artifacts:
            raise ValueError("SUCCESS ServiceResult requires data or artifacts")
        return self

    @property
    def ok(self) -> bool:
        return self.status == StatusEnum.SUCCESS


class ParseRequest(_StrictModel):
    source_type: SourceType
    base_dir: Optional[Path] = None
    gstin_folder: Optional[str] = None
    periods: List[str] = Field(default_factory=list)
    fy: Optional[str] = None
    file_paths: List[Path] = Field(default_factory=list)
    directory_path: Optional[Path] = None
    db_path: Optional[Path] = None
    execution_mode: ExecutionMode = Field(
        default=ExecutionMode.ASK,
        validation_alias=AliasChoices("execution_mode", "source_mode", "source"),
    )
    parser_hint: Optional[str] = None
    include_cancelled: bool = False
    options: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_input_shape(self) -> "ParseRequest":
        has_download_root = self.base_dir is not None and bool(self.gstin_folder)
        has_direct_input = bool(self.file_paths) or self.directory_path is not None
        if not has_download_root and not has_direct_input:
            raise ValueError("ParseRequest needs base_dir+gstin_folder or direct file input")
        if has_download_root and not (self.periods or self.fy or self.options):
            raise ValueError("ParseRequest with base_dir+gstin_folder needs periods, fy, or explicit options")
        return self


class ConsoRequest(_StrictModel):
    source_type: SourceType
    base_dir: Path
    gstin_folder: str
    periods: List[str] = Field(default_factory=list)
    db_path: Optional[Path] = None
    execution_mode: ExecutionMode = Field(
        default=ExecutionMode.AUTO,
        validation_alias=AliasChoices("execution_mode", "source_mode", "source"),
    )
    allow_missing_periods: bool = False
    return_source: bool = False

    @model_validator(mode="after")
    def _validate_periods(self) -> "ConsoRequest":
        if not self.periods:
            raise ValueError("ConsoRequest requires at least one period")
        return self


class ValidationRequest(_StrictModel):
    source_type: SourceType = SourceType.GSTR1
    base_dir: Path
    gstin_folder: str
    periods: List[str] = Field(default_factory=list)
    tolerance: float = 1.0

    @model_validator(mode="after")
    def _ensure_validation_inputs(self) -> "ValidationRequest":
        if not self.periods:
            raise ValueError("ValidationRequest requires at least one period")
        return self


class RecoRequest(_StrictModel):
    reco_kind: str
    base_dir: Path
    gstin_folder: str
    periods: List[str] = Field(default_factory=list)
    fy: Optional[str] = None
    db_path: Optional[Path] = None
    execution_mode: ExecutionMode = Field(
        default=ExecutionMode.ASK,
        validation_alias=AliasChoices("execution_mode", "source_mode", "source"),
    )
    purchase_register_xlsx: Optional[Path] = None
    annual_8a_xlsx: Optional[Path] = None
    annual_8a_paths: List[Path] = Field(default_factory=list)
    purchase_source_path: Optional[Path] = None
    purchase_sheet_name: Optional[str] = None
    purchase_header_row: Optional[int] = None
    purchase_column_mapping: Dict[str, int] = Field(default_factory=dict)
    base_source_kind: str = "gstr1"
    gstr1_paths: List[Path] = Field(default_factory=list)
    gstr1_pdf_paths: List[Path] = Field(default_factory=list)
    gstr2b_paths: List[Path] = Field(default_factory=list)
    gstr3b_paths: List[Path] = Field(default_factory=list)
    ewb_source_kind: str = "gst_portal"
    ewb_paths: List[Path] = Field(default_factory=list)
    einv_paths: List[Path] = Field(default_factory=list)
    anchor_path: Optional[Path] = None
    satellite_1_path: Optional[Path] = None
    anchor_label: str = "Dataset 1"
    satellite_1_label: str = "Dataset 2"
    purchase_rows: List[Dict[str, Any]] = Field(default_factory=list)
    purchase_import_ref: Optional[str] = None
    input_origin: str = "inline"
    review_state: Dict[str, Any] = Field(default_factory=dict)
    algo_config: Dict[str, Any] = Field(default_factory=dict)
    allow_partial_sources: bool = False
    include_cancelled_einv: bool = False
    hide_zero_tax_cols: bool = False
    fuzzy_threshold: float = 0.85
    match_tolerance: float = 0.05
    taxable_tolerance: float = 1.0
    date_tolerance_days: int = 0
    strip_leading_zeros: bool = False
    party_name_source: str = "auto"
    allow_missing_periods: bool = False

    @model_validator(mode="after")
    def _ensure_reco_inputs(self) -> "RecoRequest":
        normalized_kind = str(self.reco_kind or "").strip().lower()
        if normalized_kind == "gstr8a_vs_2b":
            if self.annual_8a_xlsx is None and not self.annual_8a_paths:
                raise ValueError("gstr8a_vs_2b requires an annual GSTR 8A workbook")
            return self
        if normalized_kind == "random_reco":
            if self.anchor_path is None or self.satellite_1_path is None:
                raise ValueError("random_reco requires anchor_path and satellite_1_path")
            return self
        if not self.periods and not self.fy:
            raise ValueError("RecoRequest requires periods or fy")
        if self.input_origin not in {"file-mapped", "file", "tally", "inline"}:
            raise ValueError("RecoRequest input_origin is invalid")
        if normalized_kind in {"purchase_vs_2b", "sales_vs_gstr1"}:
            has_purchase_file = self.purchase_register_xlsx is not None
            has_purchase_rows = bool(self.purchase_rows) or bool(self.purchase_import_ref)
            if has_purchase_file == has_purchase_rows:
                raise ValueError(
                    f"{self.reco_kind} requires exactly one of purchase_register_xlsx or imported purchase rows"
                )
        if normalized_kind == "outward_vs_ewb_einv":
            if self.base_source_kind not in {"gstr1", "books"}:
                raise ValueError("outward_vs_ewb_einv requires base_source_kind gstr1 or books")
            if (
                self.base_source_kind == "books"
                and self.purchase_register_xlsx is None
                and not self.purchase_rows
                and not self.purchase_import_ref
            ):
                raise ValueError("Sales Register requires a workbook or imported rows")
            if not self.ewb_paths:
                raise ValueError("Select at least one E-Way Bill source")
        return self


class ExportRequest(_StrictModel):
    base_dir: Path
    gstin_folder: str
    periods: List[str] = Field(default_factory=list)
    from_period: Optional[str] = None
    to_period: Optional[str] = None
    return_types: List[SourceType] = Field(default_factory=list)
    execution_mode: ExecutionMode = Field(
        default=ExecutionMode.AUTO,
        validation_alias=AliasChoices("execution_mode", "source_mode", "source"),
    )
    db_path: Optional[Path] = None
    colorful: bool = False
    return_sources: bool = False
    export_gstr1: bool = False
    export_gstr2b: bool = False
    export_gstr3b: bool = False

    @field_validator("return_types", mode="before")
    @classmethod
    def _normalize_return_types(cls, value: object) -> List[SourceType]:
        if value in (None, ""):
            return []
        if isinstance(value, (list, tuple, set)):
            values = list(value)
        else:
            values = [value]
        return [item if isinstance(item, SourceType) else SourceType(str(item).strip().lower()) for item in values]

    @model_validator(mode="after")
    def _derive_export_selection(self) -> "ExportRequest":
        if not self.periods:
            if self.from_period and self.to_period:
                from ..ingestion.periods import get_fy_periods, period_to_fy

                fy = period_to_fy(self.from_period)
                ordered = get_fy_periods(fy)
                if period_to_fy(self.to_period) != fy:
                    raise ValueError("ExportRequest period range must stay within one FY")
                try:
                    start = ordered.index(self.from_period)
                    end = ordered.index(self.to_period)
                except ValueError as exc:
                    raise ValueError("ExportRequest requires periods or from_period/to_period") from exc
                if end < start:
                    raise ValueError("ExportRequest requires periods or from_period/to_period")
                self.periods = ordered[start : end + 1]
            else:
                raise ValueError("ExportRequest requires periods or from_period/to_period")

        if not self.return_types:
            derived: List[SourceType] = []
            if self.export_gstr1:
                derived.append(SourceType.GSTR1)
            if self.export_gstr2b:
                derived.append(SourceType.GSTR2B)
            if self.export_gstr3b:
                derived.append(SourceType.GSTR3B)
            self.return_types = derived

        if not self.return_types:
            raise ValueError("ExportRequest requires at least one return type")
        invalid = [item for item in self.return_types if item not in {SourceType.GSTR1, SourceType.GSTR2B, SourceType.GSTR3B}]
        if invalid:
            raise ValueError("ExportRequest supports only GSTR1, GSTR2B, and GSTR3B")
        return self


class ParseResult(_StrictModel):
    source_type: SourceType
    file_records: List[FileRecord] = Field(default_factory=list)
    parse_metadata: List[ParseMetadata] = Field(default_factory=list)
    artifacts: List[ArtifactRef] = Field(default_factory=list)
    periods: List[str] = Field(default_factory=list)
    sections: List[str] = Field(default_factory=list)
    rows_emitted: int = 0
    source_locked: bool = False
    summary: Dict[str, Any] = Field(default_factory=dict)


class ConsoResult(_StrictModel):
    source_type: SourceType
    output_path: Optional[Path] = None
    output_artifact: Optional[ArtifactRef] = None
    row_artifact: Optional[ArtifactRef] = None
    periods: List[str] = Field(default_factory=list)
    row_count: int = 0
    source_description: str = ""
    summary: Dict[str, Any] = Field(default_factory=dict)


class ValidationResult(_StrictModel):
    source_type: SourceType = SourceType.GSTR1
    workbook_path: Optional[Path] = None
    workbook_artifact: Optional[ArtifactRef] = None
    row_artifact: Optional[ArtifactRef] = None
    matched_rows: int = 0
    mismatch_rows: int = 0
    error_rows: int = 0
    periods_with_mismatches: List[str] = Field(default_factory=list)
    periods_with_errors: List[str] = Field(default_factory=list)
    summary: Dict[str, Any] = Field(default_factory=dict)


class RecoBusinessData(_StrictModel):
    reco_kind: str
    sheet_names: List[str] = Field(default_factory=list)
    periods: List[str] = Field(default_factory=list)
    present_sources: List[str] = Field(default_factory=list)
    missing_sources: List[str] = Field(default_factory=list)
    summary: Dict[str, Any] = Field(default_factory=dict)
    review_state: Dict[str, Any] = Field(default_factory=dict)
    details: Dict[str, Any] = Field(default_factory=dict)


class RecoResult(RecoBusinessData):
    output_path: Optional[Path] = None
    output_artifact: Optional[ArtifactRef] = None


class ExportResult(_StrictModel):
    output_paths: List[Path] = Field(default_factory=list)
    output_artifacts: List[ArtifactRef] = Field(default_factory=list)
    periods: List[str] = Field(default_factory=list)
    return_types: List[SourceType] = Field(default_factory=list)
    sources_by_return: Dict[str, str] = Field(default_factory=dict)
    validation_results: List[Any] = Field(default_factory=list)
    summary: Dict[str, Any] = Field(default_factory=dict)
