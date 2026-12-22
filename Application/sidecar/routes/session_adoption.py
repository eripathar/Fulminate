"""Explicit rejection recovery which retains the working system browser."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, StrictStr

from Application.browser_core.cdp_login_bridge import CDPLoginBridge
from Application.browser_core.login import cancel_portal_login
from Application.credentials.service import get_credential_service
from Application.sidecar.security import require_scope
from Application.security.authentication.routes import UserIdentity, current_user, admin_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.session_flow_models import PortalLoginActionResponse, PortalLoginCdpStartRequest


def handoff_lock(downloader) -> asyncio.Lock:
    lock = getattr(downloader, "_portal_handoff_lock", None)
    if lock is None:
        lock = downloader._portal_handoff_lock = asyncio.Lock()
    return lock


class SessionActionRoute(APIRoute):
    def get_route_handler(self):
        original_handler = super().get_route_handler()

        async def handler(request: Request):
            try:
                return await original_handler(request)
            except RequestValidationError as exc:
                if not request.url.path.endswith("/cdp-adopt-credentials"):
                    raise
                raise HTTPException(422, detail=[{"loc": error["loc"], "msg": "Invalid credential field.",
                    "type": error["type"]} for error in exc.errors()]) from None


        async def serialized(request: Request):
            from Application.sidecar.session_store import get_session
            mutation = request.method == "DELETE" or (
                request.method == "POST" and ("/login" in request.url.path or request.url.path.endswith("/profile-sync/start"))
            )
            if not mutation:
                return await handler(request)
            try:
                body = await request.json() if request.method == "POST" else request.path_params
            except ValueError:
                return await handler(request)
            downloader = get_session(str(body.get("session_id", ""))) if isinstance(body, dict) else None
            if downloader is None:
                return await handler(request)
            lock = handoff_lock(downloader)
            if lock.locked():
                raise HTTPException(409, "A portal login action is already running.")
            async with lock:
                if request.url.path.endswith("/profile-sync/start"):
                    if getattr(downloader, "_portal_adoption_in_progress", False) or (
                        getattr(getattr(downloader, "_session", None), "_cdp_adopted", False)
                        and not getattr(downloader, "_cdp_identity_verified", False)
                    ):
                        raise HTTPException(409, "Wait for GST login and identity verification before syncing the profile.")
                if getattr(getattr(downloader, "_session", None), "_automation_active_count", 0):
                    raise HTTPException(409, "Stop the current portal operation before changing login.")
                task = getattr(downloader, "_portal_login_task", None)
                if task is not None and not task.done() and request.method != "DELETE":
                    if not request.url.path.endswith(("/manual-continue", "/retry-auto", "/update-password")):
                        raise HTTPException(409, "Portal login is already running.")
                return await handler(request)

        return serialized


def saved_gst_client(username: str, client_id: str = ""):
    service = get_credential_service()
    lookup = username.strip()
    try:
        clients = [service.get_client(client_id)] if client_id else service.list_clients(portal_type="GST")
    except KeyError:
        return None, None
    for client in clients:
        if client["status"] != "active":
            continue
        login = next((item for item in client["logins"] if item["portal_type"] == "GST"
                      and item["status"] == "active" and item["username"] == lookup), None)
        if login:
            return client, login
    return None, None


async def require_session_access(request: Request, user: UserIdentity = Depends(current_user)) -> None:
    if request.url.path.endswith("/login/update-password"):
        admin_user(user)
    if user.role == "admin":
        return
    try:
        body = await request.json() if request.method == "POST" else request.path_params
    except ValueError:
        raise HTTPException(422, "A valid session request is required.") from None
    if not isinstance(body, dict):
        raise HTTPException(422, "A session or saved client is required.")
    session_id = str(body.get("session_id") or "")
    if session_id and not request.url.path.endswith(("/create", "/create-from-client")):
        from Application.sidecar.client_access import authorize_session
        await authorize_session(user, session_id)
        return
    else:
        client, _login = saved_gst_client(str(body.get("username") or ""), str(body.get("client_id") or "").strip())
        if client is None:
            raise HTTPException(403, "Select an assigned saved client before opening a portal session.")
        client_id = client["client_id"]
    require_client_access(user, client_id)


router = APIRouter(prefix="/session", tags=["session"], route_class=SessionActionRoute,
                   dependencies=[Depends(require_scope("ui:ordinary")), Depends(require_session_access)])


class AdoptionCredentials(BaseModel):
    session_id: str
    username: StrictStr = Field(min_length=1, max_length=255)
    password: StrictStr = Field(min_length=1, max_length=1024, repr=False)


def _response(session_id, downloader):
    return PortalLoginActionResponse(session_id=session_id,
        workflow_state=downloader._portal_login_state,
        message=downloader._portal_login_message)


async def _start_adoption(session_id: str, downloader, credentials=None):
    from Application.sidecar.routes.session_workflow_state import (
        _refresh_saved_password_for_login, set_portal_login_state, start_portal_login_task,
    )
    from Application.sidecar.session_store import get_session
    from Application.browser_core.cdp_session import CdpBrowserSession

    if not getattr(downloader, "_portal_login_rejected", False):
        raise HTTPException(409, "System-browser continuation requires a rejected GST login page.")
    if getattr(downloader, "_cdp_adoption_attempted", False):
        raise HTTPException(409, "System-browser recovery has already been attempted. Start login again.")
    old_session = downloader._session
    if not isinstance(old_session, CdpBrowserSession):
        raise HTTPException(409, "System-browser continuation requires the CDP browser engine.")
    if not str(getattr(downloader, "gstin", "")).strip():
        raise HTTPException(409, "Select a client with a GST registration before continuing.")
    profile_task = getattr(downloader, "_profile_sync_task", None)
    if profile_task is not None and not profile_task.done():
        raise HTTPException(409, "Wait for profile sync to finish before changing login.")
    existing_bridge = getattr(downloader, "_cdp_login_bridge", None)
    if existing_bridge is not None and existing_bridge.process is not None:
        raise HTTPException(409, "Close the manual import browser before choosing another recovery option.")

    await cancel_portal_login(downloader)
    if credentials is not None:
        if getattr(downloader, "login_id", ""):
            raise HTTPException(409, "Update saved credentials through the existing client login screen.")
        if credentials.username.strip() != str(downloader.username).strip():
            raise HTTPException(409, "Use the username for the selected GST login.")
        downloader.password = credentials.password
    else:
        _refresh_saved_password_for_login(downloader)
    if not downloader.password:
        set_portal_login_state(downloader, "credentials_required", "Enter the GST login credentials again. They will not be saved.")
        return _response(session_id, downloader)

    bridge = CDPLoginBridge(browser_choice=downloader.browser_choice, expected_gstin=downloader.gstin)
    handle = None
    transferred = False
    downloader._cdp_adoption_attempted = True
    downloader._portal_adoption_in_progress = True
    old_session._adoption_in_progress = True
    set_portal_login_state(downloader, "cdp_adopting", "Connecting the system browser...")
    try:
        bridge.launch()
        handle = await bridge.connect_for_adoption()
        # A fresh app-owned bridge starts at Home; never adopt an unrelated tab.
        pages = [page for page in handle.browser.contexts[0].pages if not page.is_closed()]
        from urllib.parse import urlsplit
        pages = [page for page in pages if urlsplit(page.url).scheme == "https"
                 and urlsplit(page.url).hostname == "www.gst.gov.in" and urlsplit(page.url).path == "/"]
        if len(pages) != 1:
            raise RuntimeError("The system-browser GST Home page could not be identified.")
        await pages[0].wait_for_load_state("domcontentloaded", timeout=15000)
        try:
            await pages[0].wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
        if get_session(session_id) is not downloader:
            raise RuntimeError("The portal session was closed during recovery.")
        # No login task remains and the request lock excludes other login mutations.
        await old_session.stop()
        await old_session.adopt_cdp_handle(handle, pages[0])
        bridge.release_adoption(handle)
        transferred = True
        downloader._sync_session_state()
        downloader._cdp_identity_verified = False
        set_portal_login_state(downloader, "auto_login", "Continuing GST login in the system browser...")
        start_portal_login_task(downloader)
        return _response(session_id, downloader)
    except asyncio.CancelledError:
        raise
    except Exception:
        set_portal_login_state(downloader, "error", "Could not continue in the system browser. Start login again.")
        return _response(session_id, downloader)
    finally:
        downloader._portal_adoption_in_progress = False
        old_session._adoption_in_progress = False
        if not transferred:
            downloader.password = ""
            old_session.password = ""
            if handle is not None and old_session._cdp_handle is handle:
                await old_session.stop()
                downloader._sync_session_state()
            await bridge.close()


@router.post("/login/cdp-adopt-start", response_model=PortalLoginActionResponse)
async def adopt_start(req: PortalLoginCdpStartRequest):
    from Application.sidecar.session_store import get_session
    downloader = get_session(req.session_id)
    if downloader is None:
        raise HTTPException(404, "Session not found")
    return await _start_adoption(req.session_id, downloader)


@router.post("/login/cdp-adopt-credentials", response_model=PortalLoginActionResponse)
async def adopt_credentials(req: AdoptionCredentials):
    from Application.sidecar.session_store import get_session
    downloader = get_session(req.session_id)
    if downloader is None:
        raise HTTPException(404, "Session not found")
    if getattr(downloader, "_portal_login_state", "") != "credentials_required":
        raise HTTPException(409, "This session is not requesting credentials.")
    return await _start_adoption(req.session_id, downloader, req)
