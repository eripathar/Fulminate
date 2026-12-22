from __future__ import annotations

from pydantic import BaseModel


class PortalLoginStartRequest(BaseModel):
    session_id: str


class PortalLoginManualContinueRequest(BaseModel):
    session_id: str


class PortalLoginCdpStartRequest(BaseModel):
    session_id: str


class PortalLoginCdpImportRequest(BaseModel):
    session_id: str
    close_browser: bool = False


class UpdatePasswordRequest(BaseModel):
    session_id: str
    new_password: str
    client_id: str


class PortalProfileRequest(BaseModel):
    session_id: str


class PortalLoginActionResponse(BaseModel):
    session_id: str
    workflow_state: str
    message: str = ""


class PortalProfileRequirementResponse(BaseModel):
    session_id: str
    requirement: str
    message: str = ""


class PortalProfileSyncStatusResponse(BaseModel):
    session_id: str
    state: str
    message: str = ""
    warning: str = ""
    error: str = ""
