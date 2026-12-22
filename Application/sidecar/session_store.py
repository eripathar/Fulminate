from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from types import MethodType
from pathlib import Path
from typing import Awaitable, Callable, Dict, Optional

from loguru import logger

from Application.browser_core.gst_session_identity import (
    GstSessionIdentityError,
    verify_active_gst_identity,
    invalidate_gst_identity,
)
from Application.business_workflows.settings_workflow import as_bool_setting, load_settings
from Application.main_browser_automation import GSTDownloader
from Application.processing.clients.folders import choose_folder_name_for_client
from Application.sidecar.browser_runtime import get_browser_prewarm_manager, normalize_browser_choice
from Application.browser_core.gst_engine import gst_uses_cdp
from Application.sidecar.config import resolve_app_root

_SESSIONS: Dict[str, GSTDownloader] = {}
_SESSION_KEYS: Dict[str, tuple[str, str]] = {}
_SESSION_TARGETS: Dict[str, tuple[str, str, str]] = {}
_KEY_SESSIONS: Dict[tuple[str, str], list[str]] = {}
_KEY_LOCKS: Dict[tuple[str, str], asyncio.Lock] = {}
_CURRENT_MODE: str = "headed_automated"
GSTIN_VERIFY_TIMEOUT_SEC = 3.5


@dataclass(frozen=True)
class SessionAcquireResult:
    session_id: str
    downloader: GSTDownloader
    reused: bool
    verification_state: str = "created"


def normalize_gstin(value: str) -> str:
    return str(value or "").strip().upper()


def _session_key(gstin: str, browser_choice: str) -> tuple[str, str]:
    return normalize_gstin(gstin), normalize_browser_choice(browser_choice)


def _mask_gstin(gstin: str) -> str:
    normalized = normalize_gstin(gstin)
    if len(normalized) <= 6:
        return "***"
    return f"{normalized[:2]}***{normalized[-4:]}"


def _get_key_lock(key: tuple[str, str]) -> asyncio.Lock:
    lock = _KEY_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _KEY_LOCKS[key] = lock
    return lock


def _remove_session_from_indexes(session_id: str) -> None:
    _SESSION_TARGETS.pop(session_id, None)
    key = _SESSION_KEYS.pop(session_id, None)
    if key is None:
        return
    session_ids = _KEY_SESSIONS.get(key)
    if not session_ids:
        return
    remaining = [sid for sid in session_ids if sid != session_id]
    if remaining:
        _KEY_SESSIONS[key] = remaining
    else:
        _KEY_SESSIONS.pop(key, None)


def bind_session_identity(
    session_id: str,
    *,
    gstin: str,
    gstin_folder: str = "",
    browser_choice: str = "pw",
    client_id: str = "",
    login_id: str = "",
    portal_type: str = "GST",
) -> None:
    normalized_gstin = normalize_gstin(gstin)
    if not normalized_gstin:
        return
    downloader = _SESSIONS.get(session_id)
    if downloader is None:
        return

    normalized_browser = normalize_browser_choice(browser_choice or getattr(downloader, "browser_choice", "pw"))
    key = _session_key(normalized_gstin, normalized_browser)
    old_key = _SESSION_KEYS.get(session_id)
    if normalize_gstin(getattr(downloader, "gstin", "")) != normalized_gstin or (old_key and old_key[0] != normalized_gstin):
        invalidate_gst_identity(downloader)
    if old_key and old_key != key:
        _remove_session_from_indexes(session_id)
    _SESSION_KEYS[session_id] = key
    if client_id and login_id:
        _SESSION_TARGETS[session_id] = (
            str(client_id).strip(), str(login_id).strip(), str(portal_type).strip().upper()
        )
        downloader.client_id = str(client_id).strip()
        downloader.login_id = str(login_id).strip()
        downloader.portal_type = str(portal_type).strip().upper()
    session_ids = _KEY_SESSIONS.setdefault(key, [])
    if session_id not in session_ids:
        session_ids.append(session_id)

    folder = str(gstin_folder or "").strip()
    downloader.gstin = normalized_gstin
    if folder:
        downloader.gstin_folder = folder
    session = getattr(downloader, "_session", None)
    if session is not None:
        session._manual_download_gstin = normalized_gstin
        if folder:
            session._manual_download_gstin_folder = folder


async def _verify_session_for_gstin(downloader: GSTDownloader, *, expected_gstin: str) -> str:
    if not downloader.is_browser_running():
        return "dead"
    try:
        needs_login = await asyncio.wait_for(downloader.check_login_status(), timeout=GSTIN_VERIFY_TIMEOUT_SEC)
    except Exception as exc:
        logger.warning("GSTIN reuse login-status check failed for {}: {}", _mask_gstin(expected_gstin), exc)
        return "api_failed"
    if needs_login:
        return "logged_out"

    try:
        await verify_active_gst_identity(
            downloader,
            expected_gstin,
            timeout_seconds=GSTIN_VERIFY_TIMEOUT_SEC,
        )
    except GstSessionIdentityError as exc:
        logger.warning("GSTIN reuse verification failed for {}: {}", _mask_gstin(expected_gstin), exc)
        if "does not match" in str(exc).lower():
            return "mismatch"
        return "api_failed"
    return "matched"


def _candidate_session_ids(key: tuple[str, str]) -> list[str]:
    return list(_KEY_SESSIONS.get(key, []))


async def find_reusable_session(
    gstin: str,
    browser_choice: str,
    *,
    client_id: str = "",
    login_id: str = "",
    portal_type: str = "GST",
) -> Optional[SessionAcquireResult]:
    key = _session_key(gstin, browser_choice)
    if not key[0]:
        return None

    for session_id in _candidate_session_ids(key):
        expected_target = (
            str(client_id).strip(), str(login_id).strip(), str(portal_type).strip().upper()
        )
        if client_id and login_id and _SESSION_TARGETS.get(session_id) != expected_target:
            continue
        downloader = _SESSIONS.get(session_id)
        if downloader is None or not downloader.is_browser_running():
            _remove_session_from_indexes(session_id)
            continue
        state = await _verify_session_for_gstin(downloader, expected_gstin=key[0])
        if state in {"matched", "logged_out"}:
            return SessionAcquireResult(session_id, downloader, True, state)
        logger.warning(
            "Skipping GST portal session {} for {} ({})",
            session_id,
            _mask_gstin(key[0]),
            state,
        )
    return None


async def acquire_or_create_session_for_client(
    *,
    username: str,
    password: str,
    download_dir: str,
    browser_choice: str = "pw",
    use_system_edge: bool = False,
    gstin: str = "",
    gstin_folder: str = "",
    trade_name: str = "",
    client_id: str = "",
    login_id: str = "",
    portal_type: str = "GST",
    on_created: Optional[Callable[[str], Awaitable[None]]] = None,
) -> SessionAcquireResult:
    normalized_browser = normalize_browser_choice(browser_choice, use_system_edge)
    normalized_gstin = normalize_gstin(gstin)
    if not normalized_gstin:
        session_id = create_session(username, password, download_dir, use_system_edge, normalized_browser)
        if on_created is not None:
            try:
                await on_created(session_id)
            except Exception:
                await destroy_session(session_id)
                raise
        return SessionAcquireResult(session_id, _SESSIONS[session_id], False)

    key = _session_key(normalized_gstin, normalized_browser)
    async with _get_key_lock(key):
        reusable = await find_reusable_session(
            normalized_gstin,
            normalized_browser,
            client_id=client_id,
            login_id=login_id,
            portal_type=portal_type,
        )
        if reusable is not None:
            if gstin_folder:
                bind_session_identity(
                    reusable.session_id,
                    gstin=normalized_gstin,
                    gstin_folder=gstin_folder,
                    browser_choice=normalized_browser,
                    client_id=client_id,
                    login_id=login_id,
                    portal_type=portal_type,
                )
            return reusable

        folder = str(gstin_folder or "").strip()
        if not folder:
            folder = choose_folder_name_for_client(Path(download_dir), normalized_gstin, str(trade_name or "").strip())
        session_id = create_session(
            username,
            password,
            download_dir,
            use_system_edge,
            normalized_browser,
            gstin=normalized_gstin,
            gstin_folder=folder,
            client_id=client_id,
            login_id=login_id,
            portal_type=portal_type,
        )
        if on_created is not None:
            try:
                await on_created(session_id)
            except Exception:
                await destroy_session(session_id)
                raise
        return SessionAcquireResult(session_id, _SESSIONS[session_id], False)


async def _skip_auto_profile_capture(_self) -> None:
    """Sidecar sessions use explicit React-driven profile sync instead."""
    return None


def _make_mode_switch_callback(session_id: str):
    """Return a callback that updates _CURRENT_MODE and logs the switch."""
    def _on_mode_switch(prev_mode: str, new_mode: str) -> None:
        global _CURRENT_MODE
        _CURRENT_MODE = new_mode
        from loguru import logger
        logger.info("Session {}: browser mode switched {} → {}", session_id, prev_mode, new_mode)
    return _on_mode_switch


def create_session(
    username: str,
    password: str,
    download_dir: str,
    use_system_edge: bool = False,
    browser_choice: str = "pw",
    browser_mode: str = "headed_automated",
    *,
    gstin: str = "",
    gstin_folder: str = "",
    client_id: str = "",
    login_id: str = "",
    portal_type: str = "GST",
) -> str:
    global _CURRENT_MODE
    session_id = str(uuid.uuid4())
    app_root = resolve_app_root()
    settings = load_settings(
        Path(app_root) / "app_settings.txt",
        Path(app_root) / "app_settings.json",
    ).values
    downloader = GSTDownloader(
        download_dir=download_dir,
        username=username,
        password=password,
        browser_choice=browser_choice,
        use_system_edge=use_system_edge,
        browser_mode=browser_mode,
        show_download_banner=as_bool_setting(settings, "show_download_banner", True),
        on_mode_switch=_make_mode_switch_callback(session_id),
    )
    downloader._maybe_store_client_profile_after_login = MethodType(_skip_auto_profile_capture, downloader)
    downloader._portal_login_task = None
    downloader._portal_login_state = "idle"
    downloader._portal_login_message = ""
    downloader._portal_login_error = ""
    downloader._portal_manual_continue_event = None
    downloader._profile_sync_task = None
    downloader._profile_sync_state = "idle"
    downloader._profile_sync_message = ""
    downloader._profile_sync_error = ""
    downloader._profile_sync_warning = ""
    _SESSIONS[session_id] = downloader
    prewarm_manager = get_browser_prewarm_manager()
    warm_browser = prewarm_manager.get_live_browser(browser_choice)
    if gst_uses_cdp():
        warm_handle = prewarm_manager.get_live_cdp_handle(browser_choice)
        if warm_handle is not None:
            try:
                downloader._session.use_cdp_handle(warm_handle)
                downloader._sync_session_state()
            except Exception as exc:
                logger.debug("Could not attach warm CDP browser process to session {}: {}", session_id, exc)
    elif warm_browser is not None:
        try:
            downloader._session.use_warm_browser_process(warm_browser)
            downloader._sync_session_state()
        except Exception as exc:
            logger.debug("Could not attach warm browser process to session {}: {}", session_id, exc)
    if gstin:
        bind_session_identity(
            session_id,
            gstin=gstin,
            gstin_folder=gstin_folder,
            browser_choice=browser_choice,
            client_id=client_id,
            login_id=login_id,
            portal_type=portal_type,
        )
    _CURRENT_MODE = browser_mode
    return session_id


def get_session(session_id: str) -> Optional[GSTDownloader]:
    return _SESSIONS.get(session_id)


def get_session_target(session_id: str) -> tuple[str, str, str] | None:
    return _SESSION_TARGETS.get(str(session_id or ""))


def get_session_registration(session_id: str) -> str:
    return _SESSION_KEYS.get(str(session_id or ""), ("", ""))[0]


def get_current_mode() -> str:
    """Return the browser mode of the active session, or the module-level default."""
    active = get_active_session()
    if active:
        _, downloader = active
        session = getattr(downloader, "_session", None)
        if session is not None:
            return getattr(session, "browser_mode", _CURRENT_MODE)
        return getattr(downloader, "browser_mode", _CURRENT_MODE)
    return _CURRENT_MODE


def bind_client_identity(username: str, *, gstin: str, gstin_folder: str) -> None:
    target_username = str(username or "").strip()
    if not target_username:
        return
    normalized_gstin = str(gstin or "").strip().upper()
    folder = str(gstin_folder or "").strip()
    for session_id, downloader in _SESSIONS.items():
        if str(getattr(downloader, "username", "") or "").strip() != target_username:
            continue
        if normalized_gstin:
            bind_session_identity(
                session_id,
                gstin=normalized_gstin,
                gstin_folder=folder,
                browser_choice=str(getattr(downloader, "browser_choice", "pw") or "pw"),
            )


async def destroy_session(session_id: str) -> None:
    downloader = _SESSIONS.pop(session_id, None)
    _remove_session_from_indexes(session_id)
    if not downloader:
        return
    try:
        from Application.browser_core.login import cancel_portal_login
        await cancel_portal_login(downloader)
        await downloader.stop()
    except Exception:
        pass
    bridge = getattr(downloader, "_cdp_login_bridge", None)
    if bridge is not None:
        try:
            await bridge.close()
        except Exception:
            pass


async def destroy_all_sessions() -> None:
    session_ids = list(_SESSIONS.keys())
    for session_id in session_ids:
        await destroy_session(session_id)


async def set_show_download_banner(enabled: bool) -> None:
    """Refresh the one shared browser warning setting on all live GST sessions."""
    for downloader in list(_SESSIONS.values()):
        session = getattr(downloader, "_session", None)
        update_banner = getattr(session, "set_show_download_banner", None)
        if callable(update_banner):
            await update_banner(enabled)


def session_count() -> int:
    return len(_SESSIONS)


def get_active_session() -> Optional[tuple[str, GSTDownloader]]:
    """Return (session_id, downloader) for the first browser-running session."""
    for sid, downloader in _SESSIONS.items():
        if downloader.is_browser_running():
            return sid, downloader
    return None
