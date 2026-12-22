from __future__ import annotations

from Application.sidecar.workflow_progress import WorkflowProgress, WorkflowProgressResponse

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field
from Application.sidecar.reco_request_models import RecoApiRequest


class SessionCreateRequest(BaseModel):
    username: str
    password: str
    browser_choice: str = "pw"
    use_system_edge: bool = False
    download_dir: str
    gstin: str = ""
    gstin_folder: str = ""
    client_id: str = ""


class SessionCreateFromClientRequest(BaseModel):
    username: str
    download_dir: str
    browser_choice: str = "pw"
    use_system_edge: bool = False
    gstin: str = ""
    gstin_folder: str = ""
    client_id: str = ""


class SessionResponse(BaseModel):
    session_id: str
    status: str


class ActiveSessionResponse(BaseModel):
    session_id: str
    browser_choice: str = "pw"
    browser_running: bool = False


class GlobalSettingsResponse(BaseModel):
    browser_choice: str = "pw"
    use_system_edge: bool = False
    playwright_missing_prompt_suppressed: bool = False
    show_download_banner: bool = True
    browser_mode: str = "headed_automated"
    active_session: Optional[ActiveSessionResponse] = None


class GlobalSettingsUpdateRequest(BaseModel):
    browser_choice: str = "pw"
    playwright_missing_prompt_suppressed: Optional[bool] = None
    show_download_banner: Optional[bool] = None
    browser_mode: Optional[str] = None


class BrowserRuntimeStatusResponse(BaseModel):
    playwright_chromium_available: bool = False
    system_edge_available: bool = False
    system_chrome_available: bool = False


class BrowserRuntimeInstallResponse(BaseModel):
    ok: bool = False
    message: str = ""


class LoginRequest(BaseModel):
    session_id: str


class PortalStatusRequest(BaseModel):
    session_id: str
    recover: bool = False


class PortalStatusResponse(BaseModel):
    state: str
    session_id: str
    browser_running: bool = False
    logged_in: bool = False
    message: str = ""
    workflow_state: str = "idle"
    workflow_message: str = ""
    auth_condition: str = ""
    client_id: str = ""


class DownloadSelectionExistingFileRequest(BaseModel):
    file_path: str
    file_name: str = ""
    file_size_bytes: int = 0
    health_state: str = ""


class DownloadSelectionItemRequest(BaseModel):
    period: str
    column_key: str
    state: str
    existing_files: List[DownloadSelectionExistingFileRequest] = Field(default_factory=list)


class DownloadFilingPrompt(BaseModel):
    decision_id: str
    period: str
    retry_save: bool = False


class DownloadFilingReply(BaseModel):
    decision_id: str
    choice: Literal["download", "skip"]


class DownloadStartRequest(BaseModel):
    session_id: str
    periods: List[str]
    browser_downloads: List[List[str]]
    api_return_types: List[str]
    selected_items: List[DownloadSelectionItemRequest] = Field(default_factory=list)
    conflict_action: str = "skip"
    background_mode: str = "wait"
    gstr1_browser_generation: Literal["wait", "defer", "recheck"] = "wait"
    review_gstr3b_filing: bool = False


class DownloadJobStatsResponse(BaseModel):
    downloaded: int = 0
    skipped_existing: int = 0
    overwritten: int = 0
    skipped: int = 0
    failed: int = 0


class DownloadItemStatusResponse(BaseModel):
    item: str
    period: str
    column_key: str
    status: str = "queued"
    attempt: int = 0
    source: str = ""
    message: str = ""
    error: str = ""


class JobStatusResponse(BaseModel):
    progress: Optional[WorkflowProgress] = None
    job_id: str
    status: str
    files_downloaded: int
    files: List[str] = Field(default_factory=list)
    message: str
    errors: List[str] = Field(default_factory=list)
    stats: Optional[DownloadJobStatsResponse] = None
    completed_labels: List[str] = Field(default_factory=list)
    item_results: Dict[str, DownloadItemStatusResponse] = Field(default_factory=dict)
    resource_released: bool = False
    index_error: str = ""
    completed_with_item_errors: bool = False
    filing_prompt: DownloadFilingPrompt | None = None


class CookiesResponse(BaseModel):
    session_id: str
    cookies: Dict[str, str]
    error: Optional[str] = None
    auth_condition: str = ""


class NavigateRequest(BaseModel):
    session_id: str
    page_id: str


class ScoreWeightItemResponse(BaseModel):
    label: str
    weight: str


class ScoreWeightGroupResponse(BaseModel):
    title: str
    items: List[ScoreWeightItemResponse] = Field(default_factory=list)


class PurchaseRecoTemplateRequest(BaseModel):
    gstin_folder: str = Field(min_length=1)
    base_dir: str = ""
    template_name: str = ""


class PurchaseRecoTemplateResponse(BaseModel):
    stored_path: str
    file_name: str
    sheet_names: List[str] = Field(default_factory=list)


class RecoFileUploadResponse(BaseModel):
    stored_path: str
    file_name: str
    sheet_names: List[str] = Field(default_factory=list)


class TallyImportApiRequest(BaseModel):
    gstin_folder: str = ""
    b2b_path: str
    b2b_sheet: str
    cdn_path: Optional[str] = None
    cdn_sheet: Optional[str] = None
    ignore_reverse_charge: bool = True


class TallyImportApiResponse(BaseModel):
    import_ref: str
    periods: List[str] = Field(default_factory=list)
    summary: str = ""
    row_count: int = 0
    warning: str = ""


class RecoOpenPathRequest(BaseModel):
    path: str
    base_dir: Optional[str] = None


class RecoJobStatusResponse(BaseModel):
    job_id: str
    status: str
    message: str = ""
    last_message: str = ""
    messages: List[str] = Field(default_factory=list)
    progress: Optional[WorkflowProgress] = None
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    available_actions: List[str] = Field(default_factory=list)
    data: Optional[Dict[str, Any]] = None


class DownloadsMatrixRequest(BaseModel):
    gstin_folder: str = ""
    gstin: str = ""


class DownloadsSyncRequest(BaseModel):
    rebuild_index: bool = False
    gstin_folder: str = ""
    gstin: str = ""


class DownloadsConnectRequest(BaseModel):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    login_id: str = Field(min_length=1)
    username: str = ""
    gstin: str = ""
    gstin_folder: str = ""


class DownloadMatrixGroupColumnResponse(BaseModel):
    key: str
    label: str
    actionable: bool
    visible: bool = True
    phase: str


class DownloadMatrixGroupResponse(BaseModel):
    group_label: str
    columns: List[DownloadMatrixGroupColumnResponse] = Field(default_factory=list)


class DownloadMatrixCellResponse(BaseModel):
    state: str
    actionable: bool
    disabled: bool
    selected: bool = False
    phase: str = "current"
    meta: Optional[Dict[str, Any]] = None


class DownloadMatrixMonthRowResponse(BaseModel):
    period: str
    label: str
    cells: Dict[str, DownloadMatrixCellResponse] = Field(default_factory=dict)


class DownloadMatrixFinancialYearSummaryResponse(BaseModel):
    available_count: int = 0
    total_count: int = 0
    is_partial: bool = False


class DownloadMatrixFinancialYearResponse(BaseModel):
    fy: str
    label: str
    rows: List[DownloadMatrixMonthRowResponse] = Field(default_factory=list)
    column_summaries: Dict[str, DownloadMatrixFinancialYearSummaryResponse] = Field(default_factory=dict)
    annual_cells: Dict[str, DownloadMatrixCellResponse] = Field(default_factory=dict)


class DownloadsMatrixResponse(BaseModel):
    gstin_folder: str
    revision: str
    sync_in_progress: bool = False
    last_synced_at: Optional[str] = None
    last_error: str = ""
    index_state: str = "not_built"
    scan_status: str = "idle"
    sysgen_preparation: Dict[str, int] = Field(default_factory=dict)
    groups: List[DownloadMatrixGroupResponse] = Field(default_factory=list)
    financial_years: List[DownloadMatrixFinancialYearResponse] = Field(default_factory=list)


class DownloadsSyncResponse(BaseModel):
    gstin_folder: str
    status: str


class ConsoJobStartRequest(BaseModel):
    base_dir: str
    gstin_folder: str
    periods: List[str] = Field(default_factory=list)
    return_type: str
    validate_flag: bool = Field(default=False, alias="validate")
    session_id: str = ""
    gstr1_paths: List[str] = Field(default_factory=list)
    gstr1_pdf_paths: List[str] = Field(default_factory=list)
    gstr2b_paths: List[str] = Field(default_factory=list)
    gstr3b_paths: List[str] = Field(default_factory=list)


class ConsoMissingActionRequest(BaseModel):
    action: str
    session_id: str = ""


class ConsoJobStatusResponse(WorkflowProgressResponse):
    job_id: str
    status: str
    message: str = ""
    last_message: str = ""
    messages: List[str] = Field(default_factory=list)
    missing_payload: Optional[Dict[str, List[str]]] = None
    input_prompt: Optional[Dict[str, Any]] = None
    available_actions: List[str] = Field(default_factory=list)
    result: Optional[Dict[str, Any]] = None
    errors: List[str] = Field(default_factory=list)


class DownloadsConnectResponse(BaseModel):
    session_id: str
    status: str
    gstin: str = ""
    gstin_folder: str = ""


class LedgerExportStartRequest(BaseModel):
    base_dir: str = ""
    gstin_folder: str
    ledger_kind: str
    periods: List[str] = Field(default_factory=list)
    hide_full_zero_columns: bool = False
    hide_total_columns: bool = False
    colorful: bool = False


class LedgerExportJobStatusResponse(BaseModel):
    job_id: str
    status: str
    message: str = ""
    output_path: str | None = None
    output_name: str | None = None
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class RefundWorkbookStartRequest(BaseModel):
    base_dir: str
    gstin_folder: str
    gstin: str = ""
    fy: str
    periods: List[str] = Field(default_factory=list)
    higher_rate: float
    lower_rate: float


class RefundWorkbookJobStatusResponse(BaseModel):
    job_id: str
    status: str
    message: str = ""
    last_message: str = ""
    messages: List[str] = Field(default_factory=list)
    output_path: str | None = None
    errors: List[str] = Field(default_factory=list)
