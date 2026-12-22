# ┌──────────────────────────────────────────────┬───────────────────┬─────────────────────────────────────────┐
# │ Method                                       │ Status            │ Canonical home                          │
# ├──────────────────────────────────────────────┼───────────────────┼─────────────────────────────────────────┤
# │ _normalize_ws                                │ DUPLICATE         │ browser_core/login.py                   │
# │ _try_parse_downtime_datetime                 │ DUPLICATE         │ browser_core/login.py                   │
# │ _scheduled_downtime_message_from_current_page│ DUPLICATE         │ browser_core/login.py                   │
# │ _get_browser_tabs_from_env                   │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ _get_tab_worker_timeout_sec_from_env         │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ _clone_for_page                              │ OWNS              │ Application/main_browser_automation.py  │
# │ _chunk_round_robin                           │ OWNS              │ Application/main_browser_automation.py  │
# │ _pdf_text_lower                              │ ALREADY_DELEGATES │ download_io.py                          │
# │ _sync_session_state                          │ OWNS              │ Application/main_browser_automation.py  │
# │ __init__                                     │ OWNS              │ Application/main_browser_automation.py  │
# │ set_profile_capture_notify_callback          │ OWNS              │ Application/main_browser_automation.py  │
# │ dismiss_portal_popups                        │ ALREADY_DELEGATES │ browser_core/popup.py                   │
# │ _schedule_portal_popup_dismiss               │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ _install_portal_popup_hooks                  │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ start                                        │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ _restore_default_download_dir                │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ _handle_manual_download                      │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ stop                                         │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ is_browser_running                           │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ extract_cookies                              │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ extract_gstin                                │ ALREADY_DELEGATES │ browser_core/gstin.py                   │
# │ _client_folder_path                          │ DUPLICATE         │ browser_core/profile.py                 │
# │ _profile_capture                             │ OWNS              │ Application/main_browser_automation.py  │
# │ _sync_profile_capture_state                  │ OWNS              │ Application/main_browser_automation.py  │
# │ _click_first                                 │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _wait_for_tab_content                        │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _open_my_profile_page                        │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _extract_profile_labels                      │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _extract_registration_date_from_body         │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _extract_visible_tables                      │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _capture_profile_payload                     │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _capture_profile_payload_via_api             │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _build_minimal_profile_payload               │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _maybe_store_client_profile_after_login      │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _filter_periods_by_registration              │ ALREADY_DELEGATES │ browser_core/profile.py                 │
# │ _nested_download_dir                         │ ALREADY_DELEGATES │ download_io.py                          │
# │ set_browser_download_dir                     │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ _apply_cdp_download_behavior                 │ ALREADY_DELEGATES │ download_io.py                          │
# │ _apply_default_download_behavior             │ ALREADY_DELEGATES │ download_io.py                          │
# │ _verify_downloaded_file                      │ ALREADY_DELEGATES │ download_io.py                          │
# │ _wait_for_new_downloaded_file                │ ALREADY_DELEGATES │ download_io.py                          │
# │ _save_blob_url_to_file                       │ ALREADY_DELEGATES │ download_io.py                          │
# │ _save_playwright_download                    │ ALREADY_DELEGATES │ download_io.py                          │
# │ _download_pdf_via_context_request            │ OWNS              │ Application/main_browser_automation.py  │
# │ _extract_period_from_text                    │ ALREADY_DELEGATES │ download_io.py                          │
# │ _period_from_fy_month                        │ ALREADY_DELEGATES │ download_io.py                          │
# │ _is_gstr1_pdf                                │ ALREADY_DELEGATES │ download_io.py                          │
# │ _validate_download_identity                  │ ALREADY_DELEGATES │ download_io.py                          │
# │ _is_gstr3b_pdf                               │ ALREADY_DELEGATES │ download_io.py                          │
# │ _is_gstr3b_sysgen_pdf                        │ ALREADY_DELEGATES │ download_io.py                          │
# │ ensure_browser_started                       │ ALREADY_DELEGATES │ browser_core/session.py                 │
# │ robust_click                                 │ OWNS              │ Application/main_browser_automation.py  │
# │ navigate_to_gst_portal                       │ OWNS              │ Application/main_browser_automation.py  │
# │ check_login_status                           │ ALREADY_DELEGATES │ browser_core/login.py                   │
# │ perform_login                                │ ALREADY_DELEGATES │ browser_core/login.py                   │
# │ handle_access_denied_error                   │ ALREADY_DELEGATES │ browser_core/login.py                   │
# │ navigate_to_returns                          │ ALREADY_DELEGATES │ navigateto.py                           │
# │ set_period_and_search                        │ ALREADY_DELEGATES │ returns/_dashboard.py                   │
# │ download_gstr1_pdf                           │ ALREADY_DELEGATES │ returns/gstr1_browser.py                │
# │ download_gstr3b_pdf                          │ ALREADY_DELEGATES │ returns/gstr3b_browser.py               │
# │ download_gstr3b_sysgen_pdf                   │ ALREADY_DELEGATES │ returns/gstr3b_browser.py               │
# │ _click_download_within_gstr2b_card           │ ALREADY_DELEGATES │ returns/gstr2b_browser.py               │
# │ download_gstr2b                              │ ALREADY_DELEGATES │ returns/gstr2b_browser.py               │
# │ download_electronic_cash_ledger              │ OWNS              │ Application/main_browser_automation.py  │
# │ download_electronic_credit_ledger            │ OWNS              │ Application/main_browser_automation.py  │
# │ download_electronic_credit_reversal_reclaimed│ OWNS              │ Application/main_browser_automation.py  │
# │ sync_notices_history                         │ OWNS              │ Application/main_browser_automation.py  │
# │ _download_returns_sequential                 │ ALREADY_DELEGATES │ orchestrator.py                         │
# │ _download_returns_multi_tab                  │ ALREADY_DELEGATES │ orchestrator.py                         │
# │ download_returns                             │ ALREADY_DELEGATES │ orchestrator.py                         │
# └──────────────────────────────────────────────┴───────────────────┴─────────────────────────────────────────┘

import asyncio
import base64
import json
import re
import os
import zipfile

from pathlib import Path

from typing import Optional, List, Callable, Awaitable, Dict, Tuple, Any

from datetime import datetime

from loguru import logger
from .mdlog import log_md
from Application.browser_core.gst_engine import gst_session_class

BrowserSession = gst_session_class()
from Application.browser_core.gst_session_identity import set_gst_page
from Application.browser_core.login import (
    GSTScheduledDowntimeError,
    LoginCoordination,
    check_login_status as core_check_login_status,
    ensure_portal_login as core_ensure_portal_login,
    handle_access_denied_error as core_handle_access_denied_error,
    perform_login as core_perform_login,
)
from Application.browser_core.portal_health import safe_goto
from Application.browser_core.popup import dismiss_portal_popups
from Application.browser_core.client_profile_store import (
    ProfileCaptureModal,
    ensure_store_profile_setting_default,
    filter_periods_before_registration,
    get_store_profile_on_first_login_setting,
    load_profile_snapshot,
    registration_date_from_snapshot,
    save_profile_snapshot,
)
from Application.processing.clients.folders import choose_folder_name_for_client
from Application.path_layout import client_profile_path, ledger_fy_dir, notices_dir, others_dir, raw_return_type_dir


def _normalize_browser_choice(browser_choice: Optional[str], use_system_edge: bool = False) -> str:
    raw = str(browser_choice or "").strip().lower()
    if raw in {"pw", "edge", "chrome"}:
        return raw
    return "edge" if use_system_edge else "pw"

import shutil

from playwright.async_api import Page, Browser, BrowserContext, TimeoutError as PlaywrightTimeoutError


def _trace_md(message: str) -> None:
    try:
        log_md("info", message)
    except Exception:
        pass

class GSTDownloader:

    @staticmethod
    def _normalize_ws(text: str) -> str:
        from Application.browser_core.login import _normalize_ws as core_normalize_ws

        # FACADE-DELEGATE: canonical impl in browser_core/login.py
        return core_normalize_ws(text)

    @staticmethod
    def _try_parse_downtime_datetime(raw: str) -> Optional[datetime]:
        from Application.browser_core.login import _try_parse_downtime_datetime as core_try_parse_downtime_datetime

        # FACADE-DELEGATE: canonical impl in browser_core/login.py
        return core_try_parse_downtime_datetime(raw)

    async def _scheduled_downtime_message_from_current_page(self) -> Optional[str]:
        from Application.browser_core.login import (
            scheduled_downtime_message_from_current_page as core_scheduled_downtime_message_from_current_page,
        )

        # FACADE-DELEGATE: canonical impl in browser_core/login.py
        return await core_scheduled_downtime_message_from_current_page(self.page)

    @staticmethod
    def _get_browser_tabs_from_env(default: int = 1) -> int:
        return BrowserSession.get_browser_tabs_from_env(default)

    @staticmethod
    def _get_tab_worker_timeout_sec_from_env(default: int = 900) -> int:
        return BrowserSession.get_tab_worker_timeout_sec_from_env(default)

    def _clone_for_page(self, page: Page) -> "GSTDownloader":
        """Create a clone that shares the same context but uses a different tab (Page)."""
        clone = GSTDownloader(
            download_dir=str(self.download_dir),
            username=self.username,
            password=self.password,
            persistent_profile_dir=str(self.persistent_profile_dir) if self.persistent_profile_dir else None,
            captcha_prompt_callback=self.captcha_prompt_callback,
            browser_choice=getattr(self, "browser_choice", "pw"),
            use_system_edge=getattr(self, "use_system_edge", False),
            profile_capture_notify_callback=getattr(self, "profile_capture_notify_callback", None),
        )

        clone._session = self._session.clone_for_page(page)
        clone._sync_session_state()
        clone.gstin = self.gstin
        clone.business_name = self.business_name
        clone.gstin_folder = self.gstin_folder
        clone._profile_capture_attempted_gstins = self._profile_capture_attempted_gstins
        clone._profile_capture_lock = self._profile_capture_lock  # shared lock for concurrent-tab safety
        coordination = getattr(self, "_login_coordination", None)
        if not isinstance(coordination, LoginCoordination):
            coordination = LoginCoordination()
            self._login_coordination = coordination
        clone._login_coordination = coordination
        return clone

    @staticmethod
    def _chunk_round_robin(items: List[str], chunks: int) -> List[List[str]]:
        if chunks <= 1:
            return [list(items)]
        out: List[List[str]] = [[] for _ in range(chunks)]
        for idx, item in enumerate(items):
            out[idx % chunks].append(item)
        return [c for c in out if c]

    @staticmethod
    def _pdf_text_lower(filepath: Path, max_pages: int = 2) -> str:
        from Application.processing.download_io import pdf_text_lower

        return pdf_text_lower(filepath, max_pages)

    def _sync_session_state(self) -> None:
        self.playwright = getattr(self._session, "playwright", None)
        self.browser = self._session.browser
        self.context = self._session.context
        set_gst_page(self, self._session.page)
        self._cdp_download_dir = getattr(self._session, "_cdp_download_dir", None)
        self._manual_download_capture_enabled = getattr(self._session, "_manual_download_capture_enabled", True)

    def __init__(
        self,
        download_dir: str = "./Downloads",
        username: str = "",
        password: str = "",
        persistent_profile_dir: Optional[str] = None,
        captcha_prompt_callback: Optional[Callable[[], Awaitable[bool]]] = None,
        browser_choice: Optional[str] = None,
        use_system_edge: bool = False,
        download_notify_callback: Optional[Callable[[str], None]] = None,
        profile_capture_notify_callback: Optional[Callable[[str], None]] = None,
        show_download_banner: Optional[bool] = None,
        browser_mode: str = "headed_automated",
        on_mode_switch=None,
    ):
        # Ensure download_dir is absolute and exists
        self.download_dir = Path(download_dir).expanduser().resolve()
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self._base_download_dir = self.download_dir

        self.username = username
        self.password = password
        self.gstin = None
        self.business_name = ""
        self.gstin_folder = None  # GSTIN_TradeName folder name
        self._current_fy = None
        self._current_period = None
        self._current_quarter = None
        self._current_period_label = None
        self._profile_capture_attempted_gstins: set = set()
        self._profile_capture_lock: asyncio.Lock = asyncio.Lock()
        self._login_coordination = LoginCoordination()
        self._last_profile_capture_error: str = ""
        self._settings_path = Path(__file__).parent.parent / "app_settings.txt"
        if show_download_banner is None:
            from Application.business_workflows.settings_workflow import as_bool_setting, load_settings

            settings = load_settings(self._settings_path, self._settings_path.with_suffix(".json")).values
            show_download_banner = as_bool_setting(settings, "show_download_banner", True)
        
        # Optional persistent profile directory to avoid Incognito temporary profiles
        # If provided, Playwright will launch a persistent context using this folder
        self.persistent_profile_dir = Path(persistent_profile_dir).expanduser().resolve() if persistent_profile_dir else None
        
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
        self.context: Optional[BrowserContext] = None
        self.playwright = None
        self.captcha_prompt_callback = captcha_prompt_callback
        self._login_interaction = None

        self.browser_choice = _normalize_browser_choice(browser_choice, use_system_edge)
        self.use_system_edge = self.browser_choice == "edge"
        self.download_notify_callback = download_notify_callback
        self.profile_capture_notify_callback = profile_capture_notify_callback

        # Manual downloads default to the Playwright-managed save flow.
        self._manual_download_capture_enabled = True
        self._cdp_download_dir = None

        self.browser_mode: str = browser_mode

        self._session = BrowserSession(
            download_dir=str(self.download_dir),
            username=self.username,
            password=self.password,
            persistent_profile_dir=str(self.persistent_profile_dir) if self.persistent_profile_dir else None,
            captcha_prompt_callback=self.captcha_prompt_callback,
            browser_choice=self.browser_choice,
            use_system_edge=self.use_system_edge,
            download_notify_callback=self.download_notify_callback,
            profile_capture_notify_callback=self.profile_capture_notify_callback,
            show_download_banner=show_download_banner,
            browser_mode=browser_mode,
            on_mode_switch=on_mode_switch,
        )
        self._sync_session_state()
        
        # URLs
        self.gst_home_url = "https://www.gst.gov.in"
        self.login_url = "https://services.gst.gov.in/services/login"

        try:
            ensure_store_profile_setting_default(self._settings_path)
        except Exception:
            pass

    def _close_login_interaction(self) -> None:
        interaction, self._login_interaction = getattr(self, "_login_interaction", None), None
        if interaction is not None:
            interaction.close()

    def set_profile_capture_notify_callback(self, callback: Optional[Callable[[str], None]]) -> None:
        """Register a lightweight UI callback invoked before profile shimmer modal starts."""
        self.profile_capture_notify_callback = callback
        self._session.profile_capture_notify_callback = callback

    async def dismiss_portal_popups(self) -> bool:
        return await dismiss_portal_popups(self.page)

    def _schedule_portal_popup_dismiss(self, page: Optional[Page] = None) -> None:
        return self._session._schedule_portal_popup_dismiss(page or self.page)

    def _install_portal_popup_hooks(self, page: Optional[Page]) -> None:
        return self._session._install_portal_popup_hooks(page)

    async def start(self):
        await self._session.start()
        self._sync_session_state()

    async def _restore_default_download_dir(self) -> None:
        await self._session.restore_default_download_dir()
        self._sync_session_state()

    async def _handle_manual_download(self, download) -> None:
        await self._session._handle_manual_download(
            download,
            download_notify_callback=self.download_notify_callback,
            gstin_folder=self.gstin_folder,
            gstin=self.gstin,
            download_dir=self.download_dir,
        )
        self._sync_session_state()

    def _set_manual_download_capture_enabled(self, enabled: bool) -> None:
        self._manual_download_capture_enabled = bool(enabled)
        if getattr(self, "_session", None) is not None:
            self._session._manual_download_capture_enabled = bool(enabled)

    async def configure_manual_downloads(self, destination: str) -> None:
        await self._session.configure_manual_downloads(
            destination,
            gstin_folder=self.gstin_folder,
            gstin=self.gstin,
            download_dir=self.download_dir,
        )
        self._sync_session_state()

    async def _run_with_manual_download_capture_disabled(self, action: Callable[[], Awaitable[Any]]):
        session = getattr(self, "_session", None)
        prev_downloader = getattr(self, "_manual_download_capture_enabled", True)
        prev_session = getattr(session, "_manual_download_capture_enabled", prev_downloader) if session is not None else prev_downloader
        self._set_manual_download_capture_enabled(False)
        try:
            return await action()
        finally:
            self._manual_download_capture_enabled = prev_downloader
            if session is not None:
                session._manual_download_capture_enabled = prev_session
                self._sync_session_state()

    async def stop(self):
        try:
            await self._session.stop()
        finally:
            try:
                self._close_login_interaction()
            except Exception:
                pass
            self._sync_session_state()

    def is_browser_running(self):
        running = self._session.is_browser_running()
        set_gst_page(self, self._session.page)
        return running

    async def extract_cookies(self) -> dict:
        cookies = await self._session.extract_cookies()
        self._sync_session_state()
        return cookies

    async def extract_gstin(self):
        from Application.browser_core.gstin import fetch_gstin_from_portal

        cookies = await self.extract_cookies()
        gstin, business_name = await fetch_gstin_from_portal(cookies)
        self.gstin = gstin
        self.business_name = business_name
        if self.gstin and not self.gstin_folder:
            self.gstin_folder = choose_folder_name_for_client(
                self.download_dir,
                self.gstin,
                self.business_name,
            )
        return self.gstin, self.business_name

    def _client_folder_path(self) -> Optional[Path]:
        # FACADE-DELEGATE: canonical impl in browser_core/profile.py
        return self._profile_capture()._client_folder_path()

    def _profile_capture(self):
        from Application.browser_core.profile import ProfileCapture

        return ProfileCapture(
            page=self.page,
            download_dir=self.download_dir,
            gstin=self.gstin,
            gstin_folder=self.gstin_folder,
            business_name=self.business_name,
            profile_capture_notify_callback=self.profile_capture_notify_callback,
            profile_capture_attempted_gstins=self._profile_capture_attempted_gstins,
            profile_capture_lock=self._profile_capture_lock,
            settings_path=self._settings_path,
            extract_cookies_fn=self.extract_cookies,
            navigate_to_gst_portal_fn=self.navigate_to_gst_portal,
            last_profile_capture_error=self._last_profile_capture_error,
        )

    def _sync_profile_capture_state(self, profile_capture) -> None:
        set_gst_page(self, profile_capture.page)
        self._last_profile_capture_error = getattr(profile_capture, "_last_profile_capture_error", "")
        if self._session is not None:
            self._session.page = self.page
        self._sync_session_state()

    async def _click_first(self, selectors: List[str], *, timeout: int = 3000) -> bool:
        profile_capture = self._profile_capture()
        result = await profile_capture._click_first(selectors, timeout=timeout)
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _wait_for_tab_content(self, keywords: List[str], timeout: int = 1800) -> bool:
        profile_capture = self._profile_capture()
        result = await profile_capture._wait_for_tab_content(keywords, timeout=timeout)
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _open_my_profile_page(self) -> bool:
        profile_capture = self._profile_capture()
        result = await profile_capture._navigate_to_my_profile()
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _extract_profile_labels(self, labels: List[str]) -> dict:
        profile_capture = self._profile_capture()
        result = await profile_capture._extract_profile_labels(labels)
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _extract_registration_date_from_body(self) -> Optional[str]:
        profile_capture = self._profile_capture()
        result = await profile_capture._extract_registration_date_from_body()
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _extract_visible_tables(self) -> List[dict]:
        profile_capture = self._profile_capture()
        result = await profile_capture._extract_visible_tables()
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _capture_profile_payload(self, modal: Optional[ProfileCaptureModal] = None) -> Dict[str, Any]:
        profile_capture = self._profile_capture()
        result = await profile_capture._capture_profile_payload_via_page(modal=modal)
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _capture_profile_payload_via_api(self, modal: Optional[ProfileCaptureModal] = None) -> Optional[Dict[str, Any]]:
        profile_capture = self._profile_capture()
        result = await profile_capture._capture_profile_payload_via_api(modal=modal)
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _download_registration_certificate(self, modal: Optional[ProfileCaptureModal] = None) -> Path:
        profile_capture = self._profile_capture()
        result = await profile_capture.download_registration_certificate(modal=modal)
        self._sync_profile_capture_state(profile_capture)
        return result

    def _build_minimal_profile_payload(self) -> Dict[str, Any]:
        profile_capture = self._profile_capture()
        result = profile_capture._build_minimal_profile_payload()
        self._sync_profile_capture_state(profile_capture)
        return result

    async def _maybe_store_client_profile_after_login(self) -> None:
        profile_capture = self._profile_capture()
        await profile_capture.maybe_store_after_login()
        self._sync_profile_capture_state(profile_capture)

    def _filter_periods_by_registration(self, periods: List[str]) -> Tuple[List[str], List[Dict[str, str]]]:
        profile_capture = self._profile_capture()
        result = profile_capture.filter_periods_by_registration(periods)
        self._sync_profile_capture_state(profile_capture)
        return result

    def _nested_download_dir(self, return_type, fy=None):
        from Application.processing.download_io import nested_download_dir

        return nested_download_dir(self.download_dir, self.gstin_folder, self.gstin, return_type, fy)

    async def set_browser_download_dir(self, path: Optional[str] = None):
        await self._session.set_browser_download_dir(
            path,
            gstin_folder=self.gstin_folder,
            gstin=self.gstin,
            download_dir=self.download_dir,
        )
        self._sync_session_state()

    async def _apply_cdp_download_behavior(self, page: Page, target: Path) -> None:
        from Application.processing.download_io import apply_cdp_download_behavior

        return await apply_cdp_download_behavior(page, target)

    async def _apply_default_download_behavior(self, page: Page) -> None:
        from Application.processing.download_io import apply_default_download_behavior

        return await apply_default_download_behavior(page)

    @staticmethod
    def _verify_downloaded_file(filepath):
        from Application.processing.download_io import verify_downloaded_file

        return verify_downloaded_file(filepath)

    async def _wait_for_new_downloaded_file(
        self,
        *,
        target_dir: Path,
        before_names: set[str],
        suffixes: tuple[str, ...] = (".pdf",),
        timeout_sec: float = 25.0,
    ) -> Optional[Path]:
        from Application.processing.download_io import wait_for_new_downloaded_file

        return await wait_for_new_downloaded_file(
            target_dir=target_dir,
            before_names=before_names,
            suffixes=suffixes,
            timeout_sec=timeout_sec,
        )

    async def _save_blob_url_to_file(self, blob_url: str, filepath: Path) -> bool:
        from Application.processing.download_io import save_blob_url_to_file

        return await save_blob_url_to_file(blob_url, filepath, page=self.page)

    async def _save_playwright_download(self, download, filepath: Path, download_url: Optional[str] = None) -> None:
        from Application.processing.download_io import save_playwright_download

        return await save_playwright_download(download, filepath, download_url=download_url, page=self.page)

    async def _download_pdf_via_context_request(self, url: str, filepath: Path) -> bool:
        """Download a PDF directly via Playwright context request (cookie-authenticated).

        Returns True on success, False otherwise.
        """
        try:
            if not self.context:
                return False
            if not url:
                return False

            filepath = Path(filepath)
            filepath.parent.mkdir(parents=True, exist_ok=True)

            response = await self.context.request.get(url)
            if not response.ok:
                logger.warning(f"Direct SysGen PDF request failed: HTTP {response.status} | {url}")
                return False

            body = await response.body()
            if not body:
                logger.warning(f"Direct SysGen PDF request returned empty body: {url}")
                return False

            if not body.startswith(b"%PDF"):
                content_type = response.headers.get("content-type", "unknown")
                try:
                    preview = body[:300].decode("utf-8", errors="ignore")
                except Exception:
                    preview = ""
                is_html = b"<html" in body[:200].lower() or b"<!doctype" in body[:200].lower()
                if is_html:
                    logger.warning(
                        f"_download_pdf_via_context_request: WAF/CAPTCHA HTML response intercepted. "
                        f"url={url!r} content-type={content_type!r} preview={preview[:120]!r}"
                    )
                else:
                    logger.warning(
                        f"_download_pdf_via_context_request: non-PDF payload received. "
                        f"url={url!r} content-type={content_type!r} preview={preview[:120]!r}"
                    )
                return False

            filepath.write_bytes(body)
            return filepath.exists() and filepath.stat().st_size > 0
        except Exception as e:
            logger.debug(f"Direct SysGen PDF request failed: {e}")
            return False

    @staticmethod
    def _extract_period_from_text(text: str) -> Optional[str]:
        from Application.processing.download_io import extract_period_from_text

        return extract_period_from_text(text)

    @staticmethod
    def _period_from_fy_month(fy: str, month_name: str) -> Optional[str]:
        from Application.processing.download_io import period_from_fy_month

        return period_from_fy_month(fy, month_name)

    @staticmethod
    def _is_gstr1_pdf(filepath: Path, suggested_filename: Optional[str] = None, download_url: Optional[str] = None) -> bool:
        from Application.processing.download_io import is_gstr1_pdf

        return is_gstr1_pdf(filepath, suggested_filename, download_url)

    def _validate_download_identity(
        self,
        filepath: Path,
        return_type: str,
        format_type: str,
        expected_period: Optional[str] = None,
        suggested_filename: Optional[str] = None,
        download_url: Optional[str] = None,
    ) -> bool:
        from Application.processing.download_io import validate_download_identity

        return validate_download_identity(
            filepath,
            return_type,
            format_type,
            expected_period=expected_period,
            suggested_filename=suggested_filename,
            download_url=download_url,
        )

    @staticmethod
    def _is_gstr3b_pdf(filepath: Path, suggested_filename: Optional[str] = None, download_url: Optional[str] = None) -> bool:
        from Application.processing.download_io import is_gstr3b_pdf

        return is_gstr3b_pdf(filepath, suggested_filename, download_url)

    @staticmethod
    def _is_gstr3b_sysgen_pdf(filepath: Path, suggested_filename: Optional[str] = None, download_url: Optional[str] = None) -> bool:
        from Application.processing.download_io import is_gstr3b_sysgen_pdf

        return is_gstr3b_sysgen_pdf(filepath, suggested_filename, download_url)

    async def ensure_browser_started(self):
        await self._session.ensure_browser_started()
        self._sync_session_state()
        return True

    async def robust_click(self, selectors, description, max_attempts=12, retry_interval=1):
        """
        Robust clicking mechanism that tries multiple selectors every second for up to 12 seconds.
        Useful for elements that may take time to load or become clickable.
        
        Args:
            selectors: List of CSS selectors to try
            description: Description of what we're trying to click (for logging)
            max_attempts: Maximum number of attempts (default 12 seconds)
            retry_interval: Seconds between attempts (default 1 second)
        
        Returns:
            True if successful, False if all attempts failed
        """
        logger.info(f"Attempting to click {description} (max {max_attempts} attempts)...")
        last_error = None
        for attempt in range(max_attempts):
            for selector in selectors:
                try:
                    # locator.click() waits for actionability and clicks atomically,
                    # collapsing the wait+click race into one operation.
                    # Timeout here is a backup — the click fires as soon as the element is ready.
                    locator = self.page.locator(selector).first
                    await locator.click(timeout=2000)
                    logger.info(f"Successfully clicked {description} with selector: {selector}")
                    return True
                except Exception as e:
                    last_error = e
                    is_detach = "detached" in str(e).lower() or "node is not" in str(e).lower()
                    if is_detach:
                        logger.debug(f"Attempt {attempt+1}/{max_attempts} — DOM detached for {selector}, backing off")
                        await asyncio.sleep(0.3)   # brief backoff on Angular DOM detachment
                    else:
                        logger.debug(f"Attempt {attempt+1}/{max_attempts} — {selector}: {e}")
                    continue
            if attempt < max_attempts - 1:
                await asyncio.sleep(retry_interval)
        logger.error(f"Failed to click {description} after {max_attempts} attempts. Last error: {last_error}")
        return False

    async def navigate_to_gst_portal(self):
        """Navigate to GST portal homepage"""
        if not self.page:
            raise RuntimeError("Browser not started. Call start() first.")

        await safe_goto(
            self,
            getattr(self, "gst_home_url", "https://www.gst.gov.in/"),
            wait_for="domcontentloaded",
            timeout_ms=3000,
        )
        await self.dismiss_portal_popups()
        logger.info("Navigated to GST portal")

    async def check_login_status(self):
        return await core_check_login_status(self.page, self.gst_home_url)

    async def perform_login(self):
        from Application.modules.registry import get_module_registry

        registry = get_module_registry()
        module = registry.load_interaction("captcha-interaction")
        events = registry.load_interaction("captcha-events")
        self._login_interaction = module.LoginInteraction() if module else None
        observer = events.create_login_observer() if events else None
        try:
            await core_perform_login(
                self.page,
                self.username,
                self.password,
                self.captcha_prompt_callback,
                self._login_interaction,
                observer,
            )
        finally:
            self._close_login_interaction()

    async def ensure_portal_login(
        self,
        *,
        assume_logged_in: bool = False,
        require_running_browser: bool = False,
        report_cb: Optional[Callable[[str], None]] = None,
    ) -> bool:
        return await core_ensure_portal_login(
            self,
            assume_logged_in=assume_logged_in,
            require_running_browser=require_running_browser,
            report_cb=report_cb,
        )

    async def handle_access_denied_error(self):
        if not self._session.is_browser_running():
            raise RuntimeError(
                "Browser session is no longer running. "
                "Please restart the browser via the Login panel."
            )
        new_page, login_needed = await core_handle_access_denied_error(
            self.context,
            self.page,
            self.gst_home_url,
        )
        set_gst_page(self, new_page)
        self._session.page = new_page
        self._sync_session_state()
        return login_needed

    async def navigate_to_returns(self, force_full: bool = False):
        from Application.browser_core.navigateto import NavigationHelper

        nav = NavigationHelper(self)
        success, message = await nav.navigate_to_page("returns_dashboard", force_full=force_full)
        if not success:
            raise RuntimeError(f"Navigation to Returns Dashboard failed: {message}")
        return True

    async def navigate_to_tds_tcs_credit_received(self, force_full: bool = False):
        from Application.returns.tds_tcs_credit_received_browser import (
            navigate_to_tds_tcs_credit_received as returns_navigate_to_tds_tcs_credit_received,
        )

        return await returns_navigate_to_tds_tcs_credit_received(self, force_full=force_full)

    async def set_period_and_search(self, financial_year, quarter, period):
        """Set period selection and search for returns using MCP-discovered selectors"""
        from Application.returns._dashboard import set_period_and_search as returns_set_period_and_search

        self._current_fy = financial_year
        self._current_quarter = quarter
        self._current_period_label = period
        self._current_period = self._period_from_fy_month(financial_year, period)

        return await returns_set_period_and_search(self, financial_year, quarter, period)

    # ------------------------------------------------------------------ #
    # GSTR-1 PDF Download (Browser Automation)
    # ------------------------------------------------------------------ #

    async def download_gstr1_pdf(self, io_context=None) -> Optional[str]:
        """Download GSTR-1 PDF for the currently selected period on the Returns Dashboard.

        Flow (based on GST portal structure):
          1. Click VIEW button on the GSTR-1 card
          2. Click VIEW SUMMARY button
          3. Click DOWNLOAD (PDF) button
          4. Intercept and save the PDF file
          5. Navigate back to the Returns Dashboard
        """
        from Application.returns import build_return_io_context
        from Application.returns.gstr1_browser import download_gstr1_pdf as returns_download_gstr1_pdf

        async def _run():
            return await returns_download_gstr1_pdf(self, io_context or build_return_io_context(self))

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_gstr3b_pdf(self, io_context=None) -> Optional[str]:
        """Download GSTR-3B PDF for the currently selected period on the Returns Dashboard.

        Unlike GSTR-1 (which requires VIEW -> VIEW SUMMARY -> DOWNLOAD), GSTR-3B
        has a direct Download button on the card itself that triggers the PDF
        download immediately via ``data-ng-click="downloadGSTR3Bpdf()"``.

        Flow:
          1. Find the GSTR-3B Download button on the Returns Dashboard
          2. Click it and intercept the PDF download
          3. Save the file (stays on the dashboard -- no back-navigation needed)
        """
        from Application.returns import build_return_io_context
        from Application.returns.gstr3b_browser import download_gstr3b_pdf as returns_download_gstr3b_pdf

        async def _run():
            return await returns_download_gstr3b_pdf(self, io_context or build_return_io_context(self))

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_gstr3b_sysgen_pdf(self, io_context=None) -> Optional[str]:
        """Download SYSTEM GENERATED GSTR-3B PDF for the selected period.

        Flow:
          1. Click "VIEW GSTR3B" on the GSTR-3B card from Returns Dashboard
          2. On GSTR-3B page, click "SYSTEM GENERATED GSTR-3B"
          3. Intercept and save the PDF
          4. Navigate back to Returns Dashboard
        """
        from Application.returns import build_return_io_context
        from Application.returns.gstr3b_browser import download_gstr3b_sysgen_pdf as returns_download_gstr3b_sysgen_pdf

        async def _run():
            return await returns_download_gstr3b_sysgen_pdf(self, io_context or build_return_io_context(self))

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_tds_tcs_credit_received_pdf(self, io_context=None) -> Optional[str]:
        """Download TDS and TCS credit received PDF for the selected period."""
        from Application.returns import build_return_io_context
        from Application.returns.tds_tcs_credit_received_browser import (
            download_tds_tcs_credit_received_pdf as returns_download_tds_tcs_credit_received_pdf,
        )

        async def _run():
            return await returns_download_tds_tcs_credit_received_pdf(self, io_context or build_return_io_context(self))

        return await self._run_with_manual_download_capture_disabled(_run)

    async def _click_download_within_gstr2b_card(self, format_type: str = "excel") -> tuple[bool, Optional[str], Optional[str]]:
        """Find the GSTR2B card (contains both GSTR2B and 'Auto - drafted ITC Statement') and click its Download button.
        Returns True if a click was performed, False otherwise.
        """
        from Application.returns.gstr2b_browser import click_download_within_gstr2b_card as returns_click_download_within_gstr2b_card

        return await returns_click_download_within_gstr2b_card(self, format_type)

    async def download_gstr2b(self, format_type: str = "excel", io_context=None):
        """Download GSTR2B in excel or json format using context-aware selectors from MCP testing"""
        from Application.returns import build_return_io_context
        from Application.returns.gstr2b_browser import download_gstr2b as returns_download_gstr2b

        async def _run():
            return await returns_download_gstr2b(self, format_type, io_context or build_return_io_context(self))

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_gstr9_files(self, io_context=None, **selection) -> List[str]:
        """Download the configured annual GSTR-9 dashboard exports."""
        from Application.returns import build_return_io_context
        from Application.returns.gstr9_browser import download_gstr9_files as returns_download_gstr9_files

        async def _run():
            return await returns_download_gstr9_files(self, io_context or build_return_io_context(self), **selection)

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_einv_excel(self, io_context=None) -> List[str]:
        """Download E-Invoice Excel files for the currently selected period."""
        from Application.returns import build_return_io_context
        from Application.returns.einv_browser import download_einv_excel as returns_download_einv_excel

        async def _run():
            return await returns_download_einv_excel(self, io_context or build_return_io_context(self))

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_ewb_gstr1_tables(self, io_context=None) -> List[str]:
        """Download GSTR-1 E-Way Bill-backed tables for the currently selected period."""
        from Application.returns import build_return_io_context
        from Application.returns.ewb_browser import download_ewb_gstr1_tables as returns_download_ewb_gstr1_tables

        async def _run():
            return await returns_download_ewb_gstr1_tables(self, io_context or build_return_io_context(self))

        return await self._run_with_manual_download_capture_disabled(_run)

    # ------------------------------------------------------------------ #
    # Electronic Cash Ledger (ECL) Download
    # ------------------------------------------------------------------ #

    async def download_electronic_cash_ledger(
        self,
        start_date,
        end_date,
        *,
        output_dir: Optional[str] = None,
        fy: Optional[str] = None,
        progress_callback=None,
    ) -> List[str]:
        """Download Electronic Cash Ledger for a date range (auto-chunked into monthly windows).

        Args:
            start_date: Start date (datetime.date or 'DD/MM/YYYY' string).
            end_date:   End date (datetime.date or 'DD/MM/YYYY' string).
            output_dir: Override output directory. If None, uses standard nested layout.
            fy:         Financial year string (e.g. '2025-26'). Auto-detected from start_date if None.
            progress_callback: Optional callable(msg: str) for status updates.

        Returns:
            List of saved file paths as strings.
        """
        from datetime import date as _date
        from Application.ledgers.cashledger.ecl_downloader import (
            download_ecl,
            navigate_to_ecl,
            fy_from_date,
            ECL_RETURN_TYPE,
        )

        if not self.page:
            raise RuntimeError("Browser not started. Call start() first.")

        # Parse dates if provided as strings
        if isinstance(start_date, str):
            try:
                start_date = datetime.strptime(start_date, "%d/%m/%Y").date()
            except ValueError:
                raise ValueError(
                    f"start_date must be in DD/MM/YYYY format, got: {start_date!r}. Example: '01/04/2025'"
                )
        if isinstance(end_date, str):
            try:
                end_date = datetime.strptime(end_date, "%d/%m/%Y").date()
            except ValueError:
                raise ValueError(
                    f"end_date must be in DD/MM/YYYY format, got: {end_date!r}. Example: '31/03/2026'"
                )

        # Determine output directory
        if output_dir:
            target = Path(output_dir)
        else:
            actual_fy = fy or fy_from_date(start_date)
            target = self._nested_download_dir(ECL_RETURN_TYPE, actual_fy)

        target.mkdir(parents=True, exist_ok=True)

        async def _run():
            ok = await navigate_to_ecl(self.page)
            if not ok:
                raise RuntimeError("Could not navigate to Electronic Cash Ledger page")

            saved_paths = await download_ecl(
                self.page,
                start_date,
                end_date,
                target,
                navigate=False,
                progress_callback=progress_callback,
            )
            return [str(p) for p in saved_paths]

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_electronic_credit_ledger(
        self,
        start_date,
        end_date,
        *,
        output_dir: Optional[str] = None,
        fy: Optional[str] = None,
        progress_callback=None,
    ) -> List[str]:
        """Download Electronic Credit Ledger for a date range (monthwise)."""
        from Application.ledgers.creditledger.ecrl_downloader import (
            download_ecrl,
            navigate_to_ecrl,
            fy_from_date,
            ECRL_RETURN_TYPE,
        )

        if not self.page:
            raise RuntimeError("Browser not started. Call start() first.")

        # Parse dates if provided as strings
        if isinstance(start_date, str):
            try:
                start_date = datetime.strptime(start_date, "%d/%m/%Y").date()
            except ValueError:
                raise ValueError(
                    f"start_date must be in DD/MM/YYYY format, got: {start_date!r}. Example: '01/04/2025'"
                )
        if isinstance(end_date, str):
            try:
                end_date = datetime.strptime(end_date, "%d/%m/%Y").date()
            except ValueError:
                raise ValueError(
                    f"end_date must be in DD/MM/YYYY format, got: {end_date!r}. Example: '31/03/2026'"
                )

        # Determine output directory
        if output_dir:
            target = Path(output_dir)
        else:
            actual_fy = fy or fy_from_date(start_date)
            target = self._nested_download_dir(ECRL_RETURN_TYPE, actual_fy)

        target.mkdir(parents=True, exist_ok=True)

        async def _run():
            ok = await navigate_to_ecrl(self.page)
            if not ok:
                raise RuntimeError("Could not navigate to Electronic Credit Ledger page")

            saved_paths = await download_ecrl(
                self.page,
                start_date,
                end_date,
                target,
                navigate=False,
                progress_callback=progress_callback,
            )
            return [str(p) for p in saved_paths]

        return await self._run_with_manual_download_capture_disabled(_run)

    async def download_electronic_credit_reversal_reclaimed(
        self,
        start_date,
        end_date,
        *,
        output_dir: Optional[str] = None,
        fy: Optional[str] = None,
        progress_callback=None,
    ) -> List[str]:
        """Download Electronic Credit Reversal and Re-claimed Statement for a date range."""
        from Application.ledgers.reversalreclaim.ecrr_downloader import (
            ECRR_RETURN_TYPE,
            download_ecrr,
            fy_from_date,
            navigate_to_ecrr,
            normalize_ecrr_date_range,
        )

        if isinstance(start_date, str):
            try:
                start_date = datetime.strptime(start_date, "%d/%m/%Y").date()
            except ValueError:
                raise ValueError(
                    f"start_date must be in DD/MM/YYYY format, got: {start_date!r}. Example: '01/04/2025'"
                )
        if isinstance(end_date, str):
            try:
                end_date = datetime.strptime(end_date, "%d/%m/%Y").date()
            except ValueError:
                raise ValueError(
                    f"end_date must be in DD/MM/YYYY format, got: {end_date!r}. Example: '31/03/2026'"
                )

        normalized_range = normalize_ecrr_date_range(start_date, end_date)
        if normalized_range is None:
            return []
        start_date, end_date = normalized_range

        if not self.page:
            raise RuntimeError("Browser not started. Call start() first.")

        if output_dir:
            target = Path(output_dir)
        else:
            actual_fy = fy or fy_from_date(start_date)
            target = self._nested_download_dir(ECRR_RETURN_TYPE, actual_fy)

        target.mkdir(parents=True, exist_ok=True)

        async def _run():
            ok = await navigate_to_ecrr(self.page)
            if not ok:
                raise RuntimeError("Could not navigate to ECRR page")

            saved_paths = await download_ecrr(
                self.page,
                start_date,
                end_date,
                target,
                navigate=False,
                progress_callback=progress_callback,
            )
            return [str(p) for p in saved_paths]

        return await self._run_with_manual_download_capture_disabled(_run)

    async def sync_notices_history(
        self,
        *,
        output_dir: Optional[str] = None,
        progress_callback=None,
    ) -> str:
        """Reject bypasses of the canonical Basic-first Notices service."""
        raise RuntimeError("Detailed notice capture must run through the Basic-first Notices sync service.")

    async def _download_returns_sequential(
        self,
        periods: List[str],
        downloads: List[tuple],
        assume_logged_in: bool = False,
    ) -> List[str]:
        """Complete download flow with proper navigation and error handling (single tab)."""
        from Application.orchestrator import DownloadJob, run_sequential

        job = DownloadJob(
            periods=list(periods),
            browser_downloads=list(downloads),
            api_return_types=[],
            download_dir=self.download_dir,
            gstin_folder=self.gstin_folder,
        )
        return await run_sequential(self, job, assume_logged_in=assume_logged_in)


    async def _download_returns_multi_tab(self, periods: List[str], downloads: List[tuple], tabs: int) -> List[str]:
        """Multi-tab downloader: split periods across tabs in the same logged-in context."""
        from Application.orchestrator import DownloadJob, run_multi_tab

        job = DownloadJob(
            periods=list(periods),
            browser_downloads=list(downloads),
            api_return_types=[],
            download_dir=self.download_dir,
            gstin_folder=self.gstin_folder,
        )
        return await run_multi_tab(self, job, tabs=tabs)


    async def download_returns(self, periods: List[str], downloads: List[tuple]) -> List[str]:
        """Complete download flow.

        Uses multiple tabs when env var `GSTR_BROWSER_TABS` is set to >1.
        """
        from Application.orchestrator import DownloadJob, run_downloads

        job = DownloadJob(
            periods=list(periods),
            browser_downloads=list(downloads),
            api_return_types=[],
            download_dir=self.download_dir,
            gstin_folder=self.gstin_folder,
        )
        result = await run_downloads(self, job)
        if not result.success:
            raise RuntimeError(result.message or (result.errors[0] if result.errors else "Download failed"))
        return [str(p) for p in result.files]
