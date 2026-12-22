from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from Application.browser_core.login import GSTAutomationRejectedError, WrongPasswordError, ensure_portal_login, cancel_portal_login
from Application.browser_core.login_detection import (
    PASSWORD_EXPIRED_MESSAGE,
    is_password_expired_page,
    wait_for_login_result,
)
from Application.browser_core.auth_conditions import (
    PASSWORD_EXPIRED_USER_MESSAGE,
    PortalAuthCondition,
    PortalAuthRequiredError,
)
from Application.credentials.service import get_credential_service
from Application.browser_core.client_profile_store import ensure_store_profile_setting_default
from Application.browser_core.gst_session_identity import invalidate_gst_identity
from Application.processing.clients.folders import choose_folder_name_for_client
from Application.sidecar.browser_runtime import resolve_browser_runtime_choice
from Application.sidecar.profile_sync_service import sync_profile_headless
from Application.sidecar.session_auth import is_portal_authenticated
from Application.sidecar.session_store import bind_session_identity, destroy_session, get_session


PORTAL_BROWSER_CLOSED_MESSAGE = "Portal browser is closed."
MANUAL_LOGIN_TIMEOUT_SECONDS = 120.0


def _refresh_saved_password_for_login(downloader: Any) -> None:
    """Load the latest saved GST secret only at an explicit login attempt."""
    login_id = str(getattr(downloader, "login_id", "") or "").strip()
    if not login_id:
        return
    lease = get_credential_service().acquire_lease(login_id)
    if lease.portal_type != "GST":
        raise RuntimeError("A GST login is required.")
    downloader.username = lease.username
    downloader.password = lease.password
    if getattr(downloader, "_session", None) is not None:
        downloader._session.password = lease.password


def seed_client_identity(downloader: Any, *, download_dir: str, gstin: str, trade_name: str) -> None:
    normalized_gstin = str(gstin or "").strip().upper()
    if not normalized_gstin:
        return
    folder_name = choose_folder_name_for_client(Path(download_dir), normalized_gstin, str(trade_name or "").strip())
    if str(getattr(downloader, "gstin", "") or "").strip().upper() != normalized_gstin:
        invalidate_gst_identity(downloader)
    downloader.gstin = normalized_gstin
    downloader.gstin_folder = folder_name


def get_manual_continue_event(downloader: Any) -> asyncio.Event:
    event = getattr(downloader, "_portal_manual_continue_event", None)
    if event is None:
        event = asyncio.Event()
        downloader._portal_manual_continue_event = event
    return event


def set_portal_login_state(downloader: Any, state: str, message: str = "", error: str = "") -> None:
    downloader._portal_login_state = str(state or "idle")
    downloader._portal_login_message = str(message or "")
    downloader._portal_login_error = str(error or "")


async def stop_portal_login_for_closed_browser(downloader: Any) -> None:
    event = getattr(downloader, "_portal_manual_continue_event", None)
    if isinstance(event, asyncio.Event):
        event.set()

    await cancel_portal_login(downloader)
    set_portal_login_state(downloader, "idle", "", "")


async def _verify_selected_identity(downloader: Any) -> None:
    if str(getattr(downloader, "gstin", "") or "").strip():
        from Application.browser_core.gst_session_identity import verify_active_gst_identity
        await verify_active_gst_identity(downloader, str(getattr(downloader, "gstin", "")))
        if getattr(getattr(downloader, "_session", None), "_cdp_adopted", False):
            downloader._cdp_identity_verified = True


async def run_portal_login(downloader: Any) -> None:
    downloader._portal_login_rejected = False
    if str(getattr(downloader, "gstin", "") or "").strip():
        invalidate_gst_identity(downloader)
    manual_event = get_manual_continue_event(downloader)
    manual_event.clear()

    async def _manual_captcha_callback() -> bool:
        set_portal_login_state(
            downloader,
            "manual_required",
            "Complete login in the browser, then click 'Logged In, Continue'.",
        )
        deadline = asyncio.get_running_loop().time() + MANUAL_LOGIN_TIMEOUT_SECONDS
        while not manual_event.is_set():
            if asyncio.get_running_loop().time() >= deadline:
                raise RuntimeError("Manual GST login timed out. Start login again.")
            if not downloader.is_browser_running():
                raise RuntimeError(PORTAL_BROWSER_CLOSED_MESSAGE)
            # The captcha is completed in the browser, so do not require a second
            # click in the app once any of the shared login detectors sees success.
            page = getattr(downloader, "page", None)
            if await wait_for_login_result(page, timeout_seconds=0.2) == "authenticated":
                break
            try:
                await asyncio.wait_for(manual_event.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
        manual_event.clear()
        set_portal_login_state(
            downloader,
            "polling_manual_login",
            "Checking portal login status after manual login...",
        )
        return True

    try:
        _refresh_saved_password_for_login(downloader)
        set_portal_login_state(downloader, "auto_login", "Starting portal login...")
        needs_login = await downloader.check_login_status()
        if await is_password_expired_page(getattr(downloader, "page", None)):
            set_portal_login_state(downloader, "password_expired", PASSWORD_EXPIRED_USER_MESSAGE)
            return
        if not needs_login:
            await _verify_selected_identity(downloader)
            set_portal_login_state(downloader, "logged_in", "Portal is live.")
            return

        from Application.modules.registry import get_module_registry

        interaction = get_module_registry().load_interaction("captcha-interaction")
        if interaction is not None:
            await asyncio.to_thread(interaction.preload)
        downloader.captcha_prompt_callback = _manual_captcha_callback
        if getattr(downloader, "_session", None) is not None:
            downloader._session.captcha_prompt_callback = _manual_captcha_callback
        await ensure_portal_login(downloader)
        set_portal_login_state(downloader, "logged_in", "Portal is live.")
    except asyncio.CancelledError:
        raise
    except WrongPasswordError as exc:
        username = str(getattr(downloader, "username", "") or "")
        set_portal_login_state(downloader, "wrong_password", username, str(exc))
    except GSTAutomationRejectedError as exc:
        downloader._portal_login_rejected = bool(exc.portal_rejected)
        set_portal_login_state(
            downloader,
            "automation_rejected" if exc.portal_rejected else "error",
            "GST rejected the login page. Choose a recovery option." if exc.portal_rejected else "GST login page did not finish loading. Please retry.",
            str(exc),
        )
    except PortalAuthRequiredError as exc:
        if exc.condition == PortalAuthCondition.PASSWORD_EXPIRED:
            set_portal_login_state(downloader, "password_expired", str(exc))
            return
        set_portal_login_state(downloader, "error", str(exc), str(exc))
    except Exception as exc:
        if "PASSWORD_EXPIRED" in str(exc) or "PASSWORD_EXPIRED" in str(getattr(exc, "__cause__", "") or ""):
            set_portal_login_state(downloader, "password_expired", PASSWORD_EXPIRED_USER_MESSAGE)
            return
        from Application.credentials.login_jobs import gst_login_cause

        reason, safe_message = gst_login_cause("error", str(exc))
        set_portal_login_state(downloader, "error", safe_message, reason)
    finally:
        downloader._portal_login_task = None
        downloader.password = ""
        if getattr(downloader, "_session", None) is not None:
            downloader._session.password = ""


def start_portal_login_task(downloader: Any) -> None:
    current = getattr(downloader, "_portal_login_task", None)
    if current is not None and not current.done():
        return
    if str(getattr(downloader, "gstin", "") or "").strip():
        invalidate_gst_identity(downloader)
    downloader._portal_login_task = asyncio.create_task(run_portal_login(downloader))


def set_profile_sync_state(downloader: Any, state: str, message: str = "", warning: str = "", error: str = "") -> None:
    downloader._profile_sync_state = str(state or "idle")
    downloader._profile_sync_message = str(message or "")
    downloader._profile_sync_warning = str(warning or "")
    downloader._profile_sync_error = str(error or "")


async def run_profile_sync(downloader: Any) -> None:
    try:
        set_profile_sync_state(downloader, "running", "Preparing client profile sync...")

        def _progress(message: str) -> None:
            set_profile_sync_state(downloader, "running", message)

        result = await sync_profile_headless(
            downloader,
            progress_callback=_progress,
            navigate_home_fn=downloader.navigate_to_gst_portal,
        )
        set_profile_sync_state(
            downloader,
            result.get("state", "completed"),
            result.get("message", ""),
            result.get("warning", ""),
            "",
        )
    except Exception as exc:
        set_profile_sync_state(downloader, "error", str(exc), "", str(exc))
    finally:
        downloader._profile_sync_task = None


def start_profile_sync_task(downloader: Any) -> None:
    current = getattr(downloader, "_profile_sync_task", None)
    if current is not None and not current.done():
        return
    downloader._profile_sync_task = asyncio.create_task(run_profile_sync(downloader))


def resolve_requested_browser(browser_choice: str, use_system_edge: bool) -> tuple[str, bool]:
    try:
        return resolve_browser_runtime_choice(browser_choice, use_system_edge)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def finalize_created_session(session_id: str, *, download_dir: str, client: Any) -> None:
    downloader = get_session(session_id)
    if not downloader:
        raise HTTPException(status_code=500, detail="Session creation failed")

    if client is not None:
        seed_client_identity(
            downloader,
            download_dir=download_dir,
            gstin=str(getattr(client, "gstin", "") or "").strip().upper(),
            trade_name=str(getattr(client, "name", "") or "").strip(),
        )
        bind_session_identity(
            session_id,
            gstin=str(getattr(downloader, "gstin", "") or "").strip().upper(),
            gstin_folder=str(getattr(downloader, "gstin_folder", "") or "").strip(),
            browser_choice=str(getattr(downloader, "browser_choice", "pw") or "pw"),
            client_id=str(getattr(client, "client_id", "") or "").strip(),
            login_id=str(getattr(client, "login_id", "") or "").strip(),
            portal_type=str(getattr(client, "portal_type", "GST") or "GST").strip().upper(),
        )

    ensure_store_profile_setting_default(getattr(downloader, "_settings_path", None))
    await downloader.configure_manual_downloads("gstin_others")

    try:
        if not downloader.is_browser_running():
            await downloader.ensure_browser_started()
            await downloader.navigate_to_gst_portal()
    except Exception as exc:
        await destroy_session(session_id)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
