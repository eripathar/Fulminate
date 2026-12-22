from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


IncomeTaxCredentialKind = Literal["income_tax", "tds"]


class IncomeTaxLoginRequest(BaseModel):
    login_id: str = ""
    client_username: str = ""
    credential_kind: IncomeTaxCredentialKind = "income_tax"
    browser_choice: str = "pw"
    use_system_edge: bool = False


class IncomeTaxContinueRequest(BaseModel):
    login_id: str = Field(min_length=1)


class IncomeTaxLoginResponse(BaseModel):
    login_id: str = ""
    state: Literal[
        "logged_in",
        "confirmation_required",
        "manual_action_required",
        "missing_credentials",
        "wrong_password",
        "error",
    ]
    message: str


class IncomeTaxSessionStatusRequest(BaseModel):
    login_id: str = ""
    credential_login_id: str = ""
    client_username: str = ""
    credential_kind: IncomeTaxCredentialKind = "income_tax"


class IncomeTaxSessionStatusResponse(BaseModel):
    login_id: str = ""
    state: Literal["logged_in", "confirmation_required", "manual_action_required", "browser_closed", "client_changed", "error"]
    browser_open: bool = False
    message: str


IncomeTaxBasicDataItem = Literal["26as", "ais_tis", "prefill"]


class IncomeTaxBasicDataRequest(BaseModel):
    login_id: str = Field(min_length=1)
    assessment_year: str = Field(default="2026-27", pattern=r"^\d{4}-\d{2}$")
    items: list[IncomeTaxBasicDataItem] = Field(default_factory=lambda: ["26as", "ais_tis", "prefill"])


class IncomeTaxDownloadedFile(BaseModel):
    kind: str
    filename: str
    path: Path


class IncomeTaxBasicDataResponse(BaseModel):
    login_id: str
    state: Literal["completed", "partial", "manual_action_required", "running", "error"]
    message: str
    files: list[IncomeTaxDownloadedFile] = Field(default_factory=list)


class IncomeTaxBasicDataJobResponse(BaseModel):
    login_id: str
    job_id: str
    activity_id: str = ""
    state: Literal["queued", "running", "action_required", "succeeded", "failed", "cancelled", "manual_action_required", "error"] = "queued"
    message: str
