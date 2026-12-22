from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException

from Application.browser_core.login import WrongPasswordError, ensure_portal_login
from Application.browser_core.cdp_login_bridge import CDPLoginBridge
from Application.credentials.service import get_credential_service
from Application.sidecar.config import resolve_app_root
from Application.sidecar.profile_sync_service import get_profile_requirement
from Application.sidecar.models import (
    LoginRequest,
    PortalStatusRequest,
    PortalStatusResponse,
    SessionCreateFromClientRequest,
    SessionCreateRequest,
    SessionResponse,
)
from Application.sidecar.session_flow_models import (
    PortalLoginActionResponse,
    PortalLoginCdpImportRequest,
    PortalLoginCdpStartRequest,
    PortalLoginManualContinueRequest,
    PortalLoginStartRequest,
    PortalProfileRequest,
    PortalProfileRequirementResponse,
    PortalProfileSyncStatusResponse,
    UpdatePasswordRequest,
)
from Application.sidecar.session_auth import is_portal_authenticated
from Application.browser_core.login_detection import PASSWORD_EXPIRED_MESSAGE, is_password_expired_page
from Application.browser_core.auth_conditions import (
    PASSWORD_EXPIRED_USER_MESSAGE,
    PortalAuthCondition,
    PortalAuthRequiredError,
)
from Application.sidecar.session_store import acquire_or_create_session_for_client, destroy_session, get_session, get_session_target
from Application.sidecar.routes.session_workflow_state import (
    PORTAL_BROWSER_CLOSED_MESSAGE,
    finalize_created_session,
    get_manual_continue_event,
    resolve_requested_browser,
    set_portal_login_state,
    start_portal_login_task,
    start_profile_sync_task,
    stop_portal_login_for_closed_browser,
)
from Application.sidecar.security import require_scope

from Application.sidecar.routes.session_adoption import router, saved_gst_client
_APP_ROOT = resolve_app_root()


@router.post("/create", response_model=SessionResponse)
async def create(req: SessionCreateRequest) -> SessionResponse:
    saved, login = saved_gst_client(req.username, req.client_id.strip())
    if req.client_id.strip() and (not login or (req.gstin and req.gstin.strip().upper() != login["identifier_value"])):
        raise HTTPException(status_code=409, detail="The saved GST login changed. Reload clients and try again.")
    saved_client = SimpleNamespace(
        gstin=str(login.get("identifier_value", "")) if login else "",
        name=str(saved.get("name", "")) if saved else "",
        client_id=str(saved.get("client_id", "")) if saved else "",
        login_id=str(login.get("login_id", "")) if login else "",
        portal_type="GST",
    ) if saved else None
    browser_choice, use_system_edge = resolve_requested_browser(req.browser_choice, bool(req.use_system_edge))
    expected_gstin = str(req.gstin or getattr(saved_client, "gstin", "") or "").strip().upper()

    async def _finalize(session_id: str) -> None:
        await finalize_created_session(session_id, download_dir=req.download_dir, client=saved_client)

    result = await acquire_or_create_session_for_client(
        username=req.username,
        password=req.password,
        download_dir=req.download_dir,
        use_system_edge=use_system_edge,
        browser_choice=browser_choice,
        gstin=expected_gstin,
        gstin_folder=str(req.gstin_folder or getattr(saved_client, "gstin_folder", "") or "").strip(),
        trade_name=str(getattr(saved_client, "name", "") or "").strip(),
        client_id=str(getattr(saved_client, "client_id", "") or "").strip(),
        login_id=str(getattr(saved_client, "login_id", "") or "").strip(),
        portal_type="GST",
        on_created=_finalize,
    )
    return SessionResponse(session_id=result.session_id, status="reused" if result.reused else "created")


@router.post("/create-from-client", response_model=SessionResponse)
async def create_from_client(req: SessionCreateFromClientRequest) -> SessionResponse:
    username = str(req.username or "").strip()
    if not username:
        raise HTTPException(status_code=400, detail="Username is required.")

    saved, login = saved_gst_client(username, req.client_id.strip())
    if saved is None or login is None or (req.client_id.strip() and req.gstin and req.gstin.strip().upper() != login["identifier_value"]):
        raise HTTPException(status_code=404, detail="The saved GST login could not be found. Reload clients and try again.")
    lease = get_credential_service().acquire_lease(str(login["login_id"]))
    password = lease.password
    client = SimpleNamespace(
        gstin=login["identifier_value"],
        name=saved["name"],
        client_id=str(saved.get("client_id", "")),
        login_id=str(login.get("login_id", "")),
        portal_type="GST",
    )

    browser_choice, use_system_edge = resolve_requested_browser(req.browser_choice, bool(req.use_system_edge))
    async def _finalize(session_id: str) -> None:
        await finalize_created_session(session_id, download_dir=req.download_dir, client=client)

    result = await acquire_or_create_session_for_client(
        username=username,
        password=password,
        download_dir=req.download_dir,
        use_system_edge=use_system_edge,
        browser_choice=browser_choice,
        gstin=str(req.gstin or getattr(client, "gstin", "") or "").strip().upper(),
        gstin_folder=str(req.gstin_folder or getattr(client, "gstin_folder", "") or "").strip(),
        trade_name=str(getattr(client, "name", "") or "").strip(),
        client_id=str(getattr(client, "client_id", "") or "").strip(),
        login_id=str(getattr(client, "login_id", "") or "").strip(),
        portal_type="GST",
        on_created=_finalize,
    )
    return SessionResponse(session_id=result.session_id, status="reused" if result.reused else "created")


@router.post("/login", response_model=PortalLoginActionResponse)
async def login(req: LoginRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        needs_login = await downloader.check_login_status()
        if await is_password_expired_page(getattr(downloader, "page", None)):
            set_portal_login_state(downloader, "password_expired", PASSWORD_EXPIRED_USER_MESSAGE)
            return PortalLoginActionResponse(
                session_id=req.session_id,
                workflow_state="password_expired",
                message=PASSWORD_EXPIRED_USER_MESSAGE,
            )
        if needs_login or str(getattr(downloader, "gstin", "") or "").strip() or getattr(getattr(downloader, "_session", None), "_cdp_adopted", False):
            from Application.modules.registry import get_module_registry

            interaction = get_module_registry().load_interaction("captcha-interaction")
            if interaction is not None:
                await asyncio.to_thread(interaction.preload)
            await ensure_portal_login(downloader)
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="logged_in",
            message="Portal login successful.",
        )
    except WrongPasswordError as exc:
        username = str(getattr(downloader, "username", "") or "")
        set_portal_login_state(downloader, "wrong_password", username, str(exc))
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="wrong_password",
            message=username,
        )
    except PortalAuthRequiredError as exc:
        if exc.condition == PortalAuthCondition.PASSWORD_EXPIRED:
            set_portal_login_state(downloader, "password_expired", str(exc))
            return PortalLoginActionResponse(session_id=req.session_id, workflow_state="password_expired", message=str(exc))
        set_portal_login_state(downloader, "error", str(exc), str(exc))
        return PortalLoginActionResponse(session_id=req.session_id, workflow_state="error", message=str(exc))
    except Exception as exc:
        if "PASSWORD_EXPIRED" in str(exc) or "PASSWORD_EXPIRED" in str(getattr(exc, "__cause__", "") or ""):
            set_portal_login_state(downloader, "password_expired", PASSWORD_EXPIRED_USER_MESSAGE)
            return PortalLoginActionResponse(
                session_id=req.session_id,
                workflow_state="password_expired",
                message=PASSWORD_EXPIRED_USER_MESSAGE,
            )
        set_portal_login_state(downloader, "error", str(exc), str(exc))
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="error",
            message=str(exc),
        )


@router.post("/login/start", response_model=PortalLoginActionResponse)
async def start_login(req: PortalLoginStartRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    from Application.modules.registry import get_module_registry

    # Start model initialization with the user's login request, before any
    # browser launch or portal navigation. Do not delay the request itself.
    interaction = get_module_registry().load_interaction("captcha-interaction")
    if interaction is not None:
        asyncio.create_task(
            asyncio.to_thread(interaction.warm),
            name="captcha-worker-login-warmup",
        )
    try:
        await downloader.ensure_browser_started()
    except Exception as exc:
        set_portal_login_state(downloader, "error", str(exc), str(exc))
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="error",
            message=str(exc),
        )
    start_portal_login_task(downloader)
    return PortalLoginActionResponse(
        session_id=req.session_id,
        workflow_state=str(getattr(downloader, "_portal_login_state", "auto_login") or "auto_login"),
        message=str(getattr(downloader, "_portal_login_message", "") or "Starting portal login..."),
    )


@router.post("/login/manual-continue", response_model=PortalLoginActionResponse)
async def continue_manual_login(req: PortalLoginManualContinueRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    event = get_manual_continue_event(downloader)
    event.set()
    return PortalLoginActionResponse(
        session_id=req.session_id,
        workflow_state="polling_manual_login",
        message="Checking portal login status after manual login...",
    )


@router.post("/login/retry-auto", response_model=PortalLoginActionResponse)
async def retry_auto_login(req: PortalLoginManualContinueRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    from Application.browser_core.login import cancel_portal_login
    await cancel_portal_login(downloader)

    set_portal_login_state(downloader, "auto_login", "Retrying automatic portal login...")
    start_portal_login_task(downloader)
    return PortalLoginActionResponse(
        session_id=req.session_id,
        workflow_state="auto_login",
        message="Retrying automatic portal login...",
    )


@router.post("/login/cdp-start", response_model=PortalLoginActionResponse)
async def start_cdp_login(req: PortalLoginCdpStartRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        bridge = getattr(downloader, "_cdp_login_bridge", None)
        if bridge is None:
            browser_choice = str(getattr(downloader, "browser_choice", "edge") or "edge")
            bridge = CDPLoginBridge(
                browser_choice=browser_choice,
                expected_gstin=str(getattr(downloader, "gstin", "") or "").strip().upper(),
            )
            downloader._cdp_login_bridge = bridge
        bridge.launch()
        await bridge.open_login_page()
        set_portal_login_state(
            downloader,
            "cdp_login_waiting",
            "Complete GST login in the system browser, then continue here.",
        )
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="cdp_login_waiting",
            message="Complete GST login in the system browser, then continue here.",
        )
    except Exception as exc:
        set_portal_login_state(downloader, "cdp_import_failed", str(exc), str(exc))
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="cdp_import_failed",
            message=str(exc),
        )


@router.post("/login/cdp-import", response_model=PortalLoginActionResponse)
async def import_cdp_login(req: PortalLoginCdpImportRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    bridge = getattr(downloader, "_cdp_login_bridge", None)
    if bridge is None:
        raise HTTPException(status_code=409, detail="CDP login bridge is not running.")

    try:
        imported = await bridge.import_session()
        if not imported:
            message = str(
                getattr(
                    bridge,
                    "import_error",
                    "GST login is not complete yet. Finish login in the system browser, then continue.",
                )
                or "GST login is not complete yet. Finish login in the system browser, then continue."
            )
            set_portal_login_state(
                downloader,
                "cdp_login_waiting",
                message,
            )
            return PortalLoginActionResponse(
                session_id=req.session_id,
                workflow_state="cdp_login_waiting",
                message=message,
            )

        if req.close_browser:
            await bridge.close()
        try:
            downloader._gst_identity_verified = False
            await downloader.stop()
            imported_state = getattr(bridge, "imported_storage_state", None)
            if imported_state and getattr(downloader, "_session", None) is not None:
                downloader._session._pending_storage_state = imported_state
            await downloader.ensure_browser_started()
            await downloader.navigate_to_gst_portal()
            if await downloader.check_login_status():
                raise RuntimeError("Imported GST session was not accepted by the automated browser.")
            from Application.sidecar.routes.session_workflow_state import _verify_selected_identity
            await _verify_selected_identity(downloader)
            if not str(getattr(downloader, "gstin", "") or "").strip():
                downloader._gst_identity_verified = True
        except Exception as exc:
            set_portal_login_state(downloader, "cdp_import_failed", str(exc), str(exc))
            return PortalLoginActionResponse(
                session_id=req.session_id,
                workflow_state="cdp_import_failed",
                message=str(exc),
            )

        set_portal_login_state(downloader, "cdp_session_imported", "GST login imported. Portal is live.")
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="cdp_session_imported",
            message="GST login imported. Portal is live.",
        )
    except Exception as exc:
        set_portal_login_state(downloader, "cdp_import_failed", str(exc), str(exc))
        return PortalLoginActionResponse(
            session_id=req.session_id,
            workflow_state="cdp_import_failed",
            message=str(exc),
        )


@router.post("/login/cdp-close", response_model=PortalLoginActionResponse)
async def close_cdp_login(req: PortalLoginCdpStartRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")
    bridge = getattr(downloader, "_cdp_login_bridge", None)
    if bridge is not None:
        await bridge.close()
    return PortalLoginActionResponse(
        session_id=req.session_id,
        workflow_state=str(getattr(downloader, "_portal_login_state", "idle") or "idle"),
        message=str(getattr(downloader, "_portal_login_message", "") or ""),
    )


@router.post("/login/update-password", response_model=PortalLoginActionResponse)
async def update_password_and_retry(req: UpdatePasswordRequest) -> PortalLoginActionResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    new_password = str(req.new_password or "").strip()
    if not new_password:
        raise HTTPException(status_code=400, detail="New password is required.")

    target = get_session_target(req.session_id)
    if target is None or target[2] != "GST" or target[0] != req.client_id:
        raise HTTPException(status_code=409, detail="This portal session does not match the selected client. Sign in again.")
    service = get_credential_service()
    try:
        login = service.get_login(target[1])
        if (login["status"] != "active" or login["username"] != downloader.username
                or login["identifier_value"] != downloader.gstin):
            raise KeyError(target[1])
        service.update_login(
            target[1],
            expected_record_version=int(login["record_version"]),
            password=new_password,
        )
    except KeyError:
        raise HTTPException(status_code=409, detail="The saved GST login changed. Reload clients and try again.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    downloader.password = new_password
    if getattr(downloader, "_session", None) is not None:
        downloader._session.password = new_password

    from Application.browser_core.login import cancel_portal_login
    await cancel_portal_login(downloader)

    set_portal_login_state(downloader, "auto_login", "Retrying portal login with new password...")
    start_portal_login_task(downloader)
    return PortalLoginActionResponse(
        session_id=req.session_id,
        workflow_state="auto_login",
        message="Retrying portal login with new password...",
    )


@router.get("/status/{session_id}")
async def status(session_id: str):
    downloader = get_session(session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    browser_running, logged_in, message = await is_portal_authenticated(downloader)
    return {
        "session_id": session_id,
        "logged_in": logged_in,
        "browser_running": browser_running,
        "message": message,
    }


@router.post("/portal-status", response_model=PortalStatusResponse)
async def portal_status(req: PortalStatusRequest) -> PortalStatusResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        browser_running, logged_in, message = await is_portal_authenticated(downloader)
        if not browser_running:
            await stop_portal_login_for_closed_browser(downloader)
            return PortalStatusResponse(
                state="browser_closed",
                session_id=req.session_id,
                browser_running=False,
                logged_in=False,
                message=PORTAL_BROWSER_CLOSED_MESSAGE,
                workflow_state="idle",
                workflow_message="",
            )

        workflow_state = str(getattr(downloader, "_portal_login_state", "idle") or "idle")
        workflow_message = str(getattr(downloader, "_portal_login_message", "") or "")
        if message in {PASSWORD_EXPIRED_MESSAGE, PASSWORD_EXPIRED_USER_MESSAGE}:
            set_portal_login_state(downloader, "password_expired", PASSWORD_EXPIRED_USER_MESSAGE)
            workflow_state = "password_expired"
            workflow_message = PASSWORD_EXPIRED_USER_MESSAGE
        if logged_in and workflow_state not in {"idle", "password_expired"}:
            if workflow_state in {"manual_required", "polling_manual_login"}:
                get_manual_continue_event(downloader).set()
            set_portal_login_state(downloader, "idle", "", "")
            workflow_state = "idle"
            workflow_message = ""
            message = "Portal is live."
        if workflow_state in {"manual_required", "polling_manual_login", "auto_login", "password_expired"} and workflow_message:
            message = workflow_message
        target = get_session_target(req.session_id) if workflow_state in {"wrong_password", "password_expired"} else None
        return PortalStatusResponse(
            state="logged_in" if logged_in else "logged_out",
            session_id=req.session_id,
            browser_running=browser_running,
            logged_in=logged_in,
            message=message,
            workflow_state=workflow_state,
            workflow_message=workflow_message,
            client_id=target[0] if target and target[2] == "GST" else "",
            auth_condition="password_expired" if workflow_state == "password_expired" else ("authenticated" if logged_in else "login_required"),
        )
    except Exception as exc:
        browser_running = bool(downloader.is_browser_running())
        if not browser_running:
            await stop_portal_login_for_closed_browser(downloader)
        return PortalStatusResponse(
            state="browser_closed" if not browser_running else "logged_out",
            session_id=req.session_id,
            browser_running=browser_running,
            logged_in=False,
            message=PORTAL_BROWSER_CLOSED_MESSAGE if not browser_running else str(exc),
            workflow_state="idle" if not browser_running else str(getattr(downloader, "_portal_login_state", "idle") or "idle"),
            workflow_message="" if not browser_running else str(getattr(downloader, "_portal_login_message", "") or ""),
        )


@router.post("/profile-requirement", response_model=PortalProfileRequirementResponse)
async def profile_requirement(req: PortalProfileRequest) -> PortalProfileRequirementResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    requirement, message = get_profile_requirement(
        download_dir=Path(getattr(downloader, "download_dir", ".")),
        gstin_folder=str(getattr(downloader, "gstin_folder", "") or ""),
        gstin=str(getattr(downloader, "gstin", "") or ""),
    )
    return PortalProfileRequirementResponse(
        session_id=req.session_id,
        requirement=requirement,
        message=message,
    )


@router.post("/profile-sync/start", response_model=PortalProfileSyncStatusResponse)
async def start_profile_sync(req: PortalProfileRequest) -> PortalProfileSyncStatusResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    start_profile_sync_task(downloader)
    return PortalProfileSyncStatusResponse(
        session_id=req.session_id,
        state=str(getattr(downloader, "_profile_sync_state", "running") or "running"),
        message=str(getattr(downloader, "_profile_sync_message", "") or "Preparing client profile sync..."),
        warning="",
        error="",
    )


@router.post("/profile-sync/status", response_model=PortalProfileSyncStatusResponse)
async def profile_sync_status(req: PortalProfileRequest) -> PortalProfileSyncStatusResponse:
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    return PortalProfileSyncStatusResponse(
        session_id=req.session_id,
        state=str(getattr(downloader, "_profile_sync_state", "idle") or "idle"),
        message=str(getattr(downloader, "_profile_sync_message", "") or ""),
        warning=str(getattr(downloader, "_profile_sync_warning", "") or ""),
        error=str(getattr(downloader, "_profile_sync_error", "") or ""),
    )


@router.post("/focus")
async def focus(req: LoginRequest):
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")

    if not downloader.is_browser_running():
        await stop_portal_login_for_closed_browser(downloader)
        raise HTTPException(
            status_code=409,
            detail="Portal browser is closed. Click GST Portal to reopen.",
        )

    page = getattr(downloader, "page", None)
    if page is None or page.is_closed():
        context = getattr(downloader, "context", None)
        pages = []
        if context is not None:
            try:
                pages = [item for item in context.pages if not item.is_closed()]
            except Exception:
                pages = []
        if pages:
            page = pages[-1]
            downloader.page = page

    if page is None or page.is_closed():
        raise HTTPException(status_code=500, detail="Portal browser is not available.")

    await page.bring_to_front()
    return {"status": "focused", "session_id": req.session_id}


@router.delete("/{session_id}")
async def destroy(session_id: str):
    await destroy_session(session_id)
    return {"status": "destroyed"}
