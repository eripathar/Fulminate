"""Signed-in access to the two public feeds."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from Application.business_workflows.app_update_feed import get_app_update_feed
from Application.business_workflows.upcoming_feed import UpcomingFeed
from Application.security.authentication.routes import SESSION_HEADER, current_user, request_user
from Application.sidecar.config import resolve_app_root
from Application.sidecar.security import CallerIdentity, is_full_development_request
from Application.storage_paths import app_data_root, checked_path

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])

_APP_ROOT = resolve_app_root()
_UPCOMING = UpcomingFeed(
    _APP_ROOT / "upcoming.json",
    lambda: checked_path(app_data_root(_APP_ROOT), "upcoming-cache.json"),
)


def is_upcoming_host(request: Request) -> bool:
    caller = getattr(request.state, "caller_identity", None)
    return (isinstance(caller, CallerIdentity) and caller.caller_type in {"tauri", "browser_dev"}
            and not is_full_development_request(request))


def upcoming_flags(request: Request) -> dict[str, bool]:
    flags = getattr(request.app.state, "upcoming_flags", {})
    caller = getattr(request.state, "caller_identity", None)
    host = is_upcoming_host(request)
    remote = isinstance(caller, CallerIdentity) and (
        caller.caller_type == "remote_browser" or is_full_development_request(request)
    )
    enabled = flags.get("upcoming_enabled") is True and (host or remote)
    return {
        "upcoming_enabled": enabled,
        "upcoming_updates_enabled": enabled and host and flags.get("upcoming_updates_enabled") is True,
    }


def require_upcoming_enabled(request: Request) -> None:
    if not upcoming_flags(request)["upcoming_enabled"]:
        raise HTTPException(status_code=404, detail="Upcoming is unavailable.")


async def may_receive_upcoming_access_events(request: Request) -> bool:
    if not upcoming_flags(request)["upcoming_enabled"] or not request.headers.get(SESSION_HEADER):
        return False
    try:
        await asyncio.to_thread(request_user, request)
    except HTTPException:
        return False
    return True


@router.get("/app-update/status", tags=["app-update"])
async def get_app_update_status(request: Request) -> dict[str, object]:
    return await get_app_update_feed().status(str(request.app.version))


@router.get("/upcoming", tags=["upcoming"], dependencies=[Depends(require_upcoming_enabled)])
async def get_upcoming(request: Request, refresh: bool = False) -> dict[str, object]:
    if refresh:
        if not is_upcoming_host(request):
            raise HTTPException(status_code=403, detail="Calendar refresh is available only on the host PC.")
        if not upcoming_flags(request)["upcoming_updates_enabled"]:
            raise HTTPException(status_code=404, detail="Upcoming updates are unavailable.")
    return {"events": await _UPCOMING.events(refresh=refresh)}
