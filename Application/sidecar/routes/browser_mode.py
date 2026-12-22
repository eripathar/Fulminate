"""
browser_mode.py
REST endpoints for querying and switching the browser mode at runtime.

GET  /browser/mode   → {"mode": str, "session_saved": bool}
POST /browser/switch → {"target": str} → {"mode": str}
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from Application.browser_core import session_persistence
from Application.sidecar import session_store

router = APIRouter(prefix="/browser", tags=["browser"])

_VALID_MODES = {"headed_automated", "headed_manual"}


class BrowserModeResponse(BaseModel):
    mode: str
    session_saved: bool


class BrowserSwitchRequest(BaseModel):
    target: str


@router.get("/mode", response_model=BrowserModeResponse)
async def get_browser_mode() -> BrowserModeResponse:
    return BrowserModeResponse(
        mode=session_store.get_current_mode(),
        session_saved=session_persistence.session_exists(),
    )


def _require_admin(request: Request) -> None:
    from Application.security.authentication.routes import admin_user, request_user
    admin_user(request_user(request))


@router.post("/switch", response_model=BrowserModeResponse, dependencies=[Depends(_require_admin)])
async def switch_browser_mode(req: BrowserSwitchRequest) -> BrowserModeResponse:
    target = str(req.target or "").strip()
    if target not in _VALID_MODES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid browser mode '{target}'. Valid modes: {sorted(_VALID_MODES)}",
        )

    active = session_store.get_active_session()
    if not active:
        # No active session — just update the module-level mode
        session_store._CURRENT_MODE = target
        return BrowserModeResponse(
            mode=target,
            session_saved=session_persistence.session_exists(),
        )

    _, downloader = active
    try:
        await downloader._session.switch_mode(target)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Mode switch failed: {exc}") from exc

    return BrowserModeResponse(
        mode=session_store.get_current_mode(),
        session_saved=session_persistence.session_exists(),
    )
