"""Explicit private business preferences; runtime administration stays local."""
from __future__ import annotations

import asyncio
import json
from threading import RLock
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictBool
from Application.sidecar.routes.app_update import upcoming_flags

from Application.business_workflows.settings_workflow import (
    as_bool_setting, load_settings, save_settings,
)
from Application.business_workflows.business_preferences import (
    apply_business_preferences, business_preference_values,
)

router = APIRouter()
_SETTINGS_LOCK = RLock()


class BusinessSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    smoother_transitions: StrictBool | None = None
    respect_system_motion: StrictBool | None = None
    theme_mode: Literal["system", "light", "dark"] | None = None
    theme_accent: Literal["teal", "cobalt", "graphite"] | None = None
    two_b_conso_amendment_mode: Literal["final", "differential", "raw"] | None = None
    two_b_conso_validate_with_sysgen_gstr3b: StrictBool | None = None
    two_b_conso_include_type_slicer: StrictBool | None = None
    conso_include_first_row_subtotals: StrictBool | None = None
    gstr1_conso_validation_mode: Literal["live_formulas", "calculated_export"] | None = None
    gstr1_conso_zero_rows: Literal["show", "hide", "omit"] | None = None
    gstr1_conso_zero_columns: Literal["show", "hide", "omit"] | None = None


def _choice(values: dict, key: str, choices: set[str], default: str) -> str:
    value = str(values.get(key) or default).strip().lower()
    return value if value in choices else default


def project_settings(values: dict) -> dict:
    return {
        "browser_choice": _choice(values, "browser_choice", {"edge", "chrome", "pw"}, "edge"),
        "use_system_edge": as_bool_setting(values, "use_system_edge", True),
        "playwright_missing_prompt_suppressed": True,
        "show_download_banner": as_bool_setting(values, "show_download_banner", True),
        "keep_browser_ready": as_bool_setting(values, "keep_browser_ready", False),
        **business_preference_values(values),
        "active_session": None,
    }


def business_settings(root, changes: dict | None = None) -> dict:
    with _SETTINGS_LOCK:
        source = root / "app_settings.txt"
        if not source.exists():
            source = root / "app_settings.json"
        if changes and source.exists():
            try:
                raw = source.read_text(encoding="utf-8").strip()
                if raw and not isinstance(json.loads(raw), dict):
                    raise ValueError()
            except (ValueError, OSError):
                raise HTTPException(409, "Settings could not be read safely. Repair them on the runtime machine.") from None
        values = dict(load_settings(root / "app_settings.txt", root / "app_settings.json").values)
        baseline = dict(values)
        if changes:
            apply_business_preferences(values, changes)
            save_settings(root / "app_settings.txt", values, baseline=baseline)
        return project_settings(values)


@router.get("/settings/global")
async def settings(request: Request) -> dict:
    from Application.sidecar.routes.remote import app_root
    return {**await asyncio.to_thread(business_settings, app_root(request)), **upcoming_flags(request)}


def require_settings_admin(request: Request) -> None:
    """L17: shared settings are changed by a firm Admin only."""
    from Application.security.authentication.routes import admin_user, request_user
    admin_user(request_user(request))


@router.put("/settings/global", dependencies=[Depends(require_settings_admin)])
async def update_settings(payload: BusinessSettingsUpdate, request: Request) -> dict:
    from Application.sidecar.routes.remote import app_root
    values = await asyncio.to_thread(business_settings, app_root(request), payload.model_dump(exclude_none=True))
    return {**values, **upcoming_flags(request)}
