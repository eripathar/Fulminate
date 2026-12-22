"""Shared reconciliation launch intent for desktop and private adapters."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class RecoOperationOptions(BaseModel):
    reco_kind: str
    periods: List[str] = Field(default_factory=list)
    fy: Optional[str] = None
    purchase_sheet_name: Optional[str] = None
    purchase_header_row: Optional[int] = None
    purchase_data_start_row: Optional[int] = None
    purchase_column_mapping: Dict[str, int] = Field(default_factory=dict)
    base_source_kind: str = "gstr1"
    ewb_source_kind: str = "gst_portal"
    anchor_label: str = "Dataset 1"
    satellite_1_label: str = "Dataset 2"
    purchase_rows: List[Dict[str, Any]] = Field(default_factory=list)
    purchase_import_ref: Optional[str] = None
    review_state: Dict[str, Any] = Field(default_factory=dict)
    algo_config: Dict[str, Any] = Field(default_factory=dict)
    execution_mode: str = "ask"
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


class RecoOperationRequest(RecoOperationOptions):
    base_dir: str
    gstin_folder: str
    purchase_register_xlsx: Optional[str] = None
    annual_8a_xlsx: Optional[str] = None
    annual_8a_paths: List[str] = Field(default_factory=list)
    gstr1_paths: List[str] = Field(default_factory=list)
    gstr1_pdf_paths: List[str] = Field(default_factory=list)
    gstr2b_paths: List[str] = Field(default_factory=list)
    gstr3b_paths: List[str] = Field(default_factory=list)
    ewb_paths: List[str] = Field(default_factory=list)
    einv_paths: List[str] = Field(default_factory=list)
    anchor_path: Optional[str] = None
    satellite_1_path: Optional[str] = None
    input_origin: Optional[str] = None

    @model_validator(mode="after")
    def _validate_mapping(self):
        if self.purchase_data_start_row is not None and (
            self.purchase_header_row is None or self.purchase_data_start_row <= self.purchase_header_row
        ):
            raise ValueError("The first data row must be after the header row.")
        if self.purchase_header_row is None and not self.purchase_column_mapping:
            return self
        if self.purchase_header_row is None or self.purchase_header_row < 1 or not self.purchase_column_mapping:
            raise ValueError("Purchase mapping requires a header row and mapped columns.")
        if self.purchase_import_ref or self.purchase_rows or self.reco_kind != "purchase_vs_2b":
            raise ValueError("Purchase mapping is only valid for a file-backed Purchase vs 2B import.")
        if any(index < 1 for index in self.purchase_column_mapping.values()) or len(set(self.purchase_column_mapping.values())) != len(self.purchase_column_mapping):
            raise ValueError("Mapped source columns must be positive and unique.")
        return self
