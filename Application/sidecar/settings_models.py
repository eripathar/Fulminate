from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel


class ActiveSessionResponse(BaseModel):
    session_id: str
    browser_choice: str = "pw"
    browser_running: bool = False


class GlobalSettingsResponse(BaseModel):
    browser_choice: str = "pw"
    use_system_edge: bool = False
    mcp_security_notice_suppressed: bool = False
    playwright_missing_prompt_suppressed: bool = False
    show_download_banner: bool = True
    keep_browser_ready: bool = False
    smoother_transitions: bool = True
    skip_intro_screen: bool = False
    respect_system_motion: bool = False
    upcoming_enabled: bool = False
    upcoming_updates_enabled: bool = False
    browser_mode: str = "headed_automated"
    theme_mode: Literal["system", "light", "dark"] = "dark"
    theme_accent: Literal["teal", "cobalt", "graphite"] = "teal"
    two_b_conso_amendment_mode: Literal["final", "differential", "raw"] = "final"
    two_b_conso_validate_with_sysgen_gstr3b: bool = True
    two_b_conso_include_type_slicer: bool = False
    two_b_conso_hide_empty_amendment_columns: bool = True
    conso_include_first_row_subtotals: bool = True
    gstr1_conso_validation_mode: Literal["live_formulas", "calculated_export"] = "live_formulas"
    gstr1_conso_zero_rows: Literal["show", "hide", "omit"] = "show"
    gstr1_conso_zero_columns: Literal["show", "hide", "omit"] = "show"
    active_session: Optional[ActiveSessionResponse] = None


class GlobalSettingsUpdateRequest(BaseModel):
    browser_choice: Optional[str] = None
    mcp_security_notice_suppressed: Optional[bool] = None
    playwright_missing_prompt_suppressed: Optional[bool] = None
    show_download_banner: Optional[bool] = None
    keep_browser_ready: Optional[bool] = None
    smoother_transitions: Optional[bool] = None
    skip_intro_screen: Optional[bool] = None
    browser_mode: Optional[str] = None
    theme_mode: Optional[Literal["system", "light", "dark"]] = None
    theme_accent: Optional[Literal["teal", "cobalt", "graphite"]] = None
    two_b_conso_amendment_mode: Optional[Literal["final", "differential", "raw"]] = None
    two_b_conso_validate_with_sysgen_gstr3b: Optional[bool] = None
    two_b_conso_include_type_slicer: Optional[bool] = None
    two_b_conso_hide_empty_amendment_columns: Optional[bool] = None
    conso_include_first_row_subtotals: Optional[bool] = None
    gstr1_conso_validation_mode: Optional[Literal["live_formulas", "calculated_export"]] = None
    gstr1_conso_zero_rows: Optional[Literal["show", "hide", "omit"]] = None
    gstr1_conso_zero_columns: Optional[Literal["show", "hide", "omit"]] = None


class BrowserRuntimeStatusResponse(BaseModel):
    playwright_chromium_available: bool = False
    system_edge_available: bool = False
    system_chrome_available: bool = False


class BrowserRuntimeInstallStartResponse(BaseModel):
    job_id: str
    status: str = "running"
    message: str = ""


class BrowserRuntimeInstallJobResponse(BaseModel):
    job_id: str
    status: str = "running"
    message: str = ""
