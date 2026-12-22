from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field


class SearchTpInvalidGstinResponse(BaseModel):
    raw: str = ""
    gstin: str = ""
    message: str = ""


class SearchTpCorrectionSuggestionResponse(BaseModel):
    raw: str = ""
    original: str = ""
    corrected: str = ""
    changes: List[int] = Field(default_factory=list)


class SearchTpRecoveryCandidateResponse(BaseModel):
    gstin: str
    changes: List[int] = Field(default_factory=list)
    score: int = 0
    reason: str = ""


class SearchTpLocalRecoveryRequest(BaseModel):
    original: str
    positions: List[int] = Field(default_factory=list)
    wildcard_count: int = 1
    unrestricted: bool = False
    max_candidates: int = 20


class SearchTpLocalRecoveryResponse(BaseModel):
    original: str
    pattern: str
    selected_positions: List[int] = Field(default_factory=list)
    suggested_positions: List[int] = Field(default_factory=list)
    candidates: List[SearchTpRecoveryCandidateResponse] = Field(default_factory=list)
    pan: str | None = None
    pan_valid: bool = False
    truncated: bool = False


class SearchTpPanRecoveryRequest(BaseModel):
    pan: str
    headless: bool = True


class SearchTpPanMatchResponse(BaseModel):
    gstin: str
    state_code: str = ""
    state_name: str = ""
    legal_name: str = ""
    trade_name: str = ""
    status: str = ""


class SearchTpPanRecoveryResponse(BaseModel):
    pan: str
    matches: List[SearchTpPanMatchResponse] = Field(default_factory=list)


class SearchTpRecoveryAuditRequest(BaseModel):
    original_input: str
    recovered_gstin: str = ""
    method: str = ""
    pattern: str = ""
    changed_positions: str = ""
    pan_used: str = ""
    portal_status: str = ""
    accepted: bool = False
    error: str = ""


class SearchTpReviewResponse(BaseModel):
    valid: List[str] = Field(default_factory=list)
    invalid: List[SearchTpInvalidGstinResponse] = Field(default_factory=list)
    suggestions: List[SearchTpCorrectionSuggestionResponse] = Field(default_factory=list)
    duplicates: List[str] = Field(default_factory=list)
    ignored_headers: int = 0


class SearchTpPathReviewRequest(BaseModel):
    file_path: str
    manual_text: str = ""


class SearchTpStartRequest(BaseModel):
    gstins: List[str] = Field(default_factory=list)
    keep_browser_open: bool = False
    mode: str = "without_login"
    session_id: str = ""
    headless: bool = True
    save_screenshots: bool = False
    check_filing_status: bool = True
    filing_fy_limit: int | None = 0
    recovery_audits: List[SearchTpRecoveryAuditRequest] = Field(default_factory=list)


class SearchTpOpenPublicRequest(BaseModel):
    gstin: str
    headless: bool = False
    browser_choice: str = "pw"


class SearchTpResultResponse(BaseModel):
    gstin: str = ""
    legal_name: str = ""
    trade_name: str = ""
    registration_date: str = ""
    constitution: str = ""
    status: str = ""
    taxpayer_type: str = ""
    centre_jurisdiction: str = ""
    state_jurisdiction: str = ""
    principal_address: str = ""
    core_business_activity: str = ""
    business_activities: str = ""
    filing_rows: List[dict[str, str]] = Field(default_factory=list)


class SearchTpJobStatusResponse(BaseModel):
    job_id: str
    status: str
    message: str = ""
    last_message: str = ""
    messages: List[str] = Field(default_factory=list)
    completed: int = 0
    total: int = 0
    current_gstin: str = ""
    output_path: str | None = None
    output_name: str | None = None
    result: SearchTpResultResponse | None = None
    errors: List[str] = Field(default_factory=list)
