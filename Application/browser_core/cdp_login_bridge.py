from __future__ import annotations

import asyncio
import os
import socket
import subprocess
from pathlib import Path
from typing import Any, Optional

from loguru import logger
from playwright.async_api import Browser, Page, async_playwright

from Application.browser_core.cdp_endpoint import wait_for_owned_endpoint
from Application.browser_core.gstin import fetch_gstin_from_portal
from Application.browser_core.cdp_runtime import (
    AsyncCdpBrowserHandle,
    _is_safe_profile_directory,
    _profile_directory,
    _profile_owner_pid,
    _remove_profile,
    _stop_process_tree,
)
from Application.browser_core.login_detection import (
    PASSWORD_EXPIRED_MESSAGE,
    is_password_expired_page,
    looks_authenticated_url,
)
from Application.browser_core.popup import dismiss_portal_popups
from Application.browser_core.portal_health import detect_portal_failure

GST_HOME_URL = "https://www.gst.gov.in/"
GST_LOGIN_URL = "https://services.gst.gov.in/services/login"


class CDPLoginBridge:
    def __init__(self, *, browser_choice: str = "edge", expected_gstin: str = "") -> None:
        self.browser_choice = str(browser_choice or "edge").strip().lower()
        self.expected_gstin = str(expected_gstin or "").strip().upper()
        self.profile_dir = None
        self.port: Optional[int] = None
        self.process: Optional[subprocess.Popen] = None
        self.imported_storage_state: Optional[dict[str, Any]] = None
        self.import_error: str = ""
        self._adoption_handle: Optional[AsyncCdpBrowserHandle] = None

    def _resolve_browser_executable(self) -> Optional[str]:
        edge_candidates = (
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        )
        chrome_candidates = (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        )
        ordered = chrome_candidates if self.browser_choice == "chrome" else edge_candidates
        for candidate in (*ordered, *edge_candidates, *chrome_candidates):
            if Path(candidate).exists():
                return candidate
        return None

    @staticmethod
    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def launch(self) -> None:
        if self.process and self.process.poll() is None:
            return
        exe = self._resolve_browser_executable()
        if not exe:
            raise RuntimeError("Could not locate system Edge or Chrome for GST login.")
        self.profile_dir = _profile_directory("login-")
        self.port = self._free_port()
        args = [
            exe,
            "--remote-debugging-address=127.0.0.1",
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            GST_HOME_URL,
        ]
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
        self.process = subprocess.Popen(args, creationflags=creationflags, close_fds=True)
        logger.info("GST CDP login bridge launched pid={} port={}", self.process.pid, self.port)

    async def _connect(self) -> tuple[Any, Browser, Page]:
        if not self.port:
            raise RuntimeError("GST CDP login bridge is not running.")
        await wait_for_owned_endpoint(self.process, self.port)
        playwright = await async_playwright().start()
        try:
            browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = context.pages[0] if context.pages else await context.new_page()
            return playwright, browser, page
        except Exception:
            await playwright.stop()
            raise

    async def connect_for_adoption(self) -> AsyncCdpBrowserHandle:
        """Attach to the bridge-owned browser without creating a context or page."""
        if self._adoption_handle is not None:
            handle = self._adoption_handle
            if handle.browser.is_connected() and handle.process.poll() is None:
                return handle
            raise RuntimeError("The GST login browser is no longer available for adoption.")
        if not self.process or self.process.poll() is not None or not self.port or not self.profile_dir:
            raise RuntimeError("The GST login browser is not running.")
        if not _is_safe_profile_directory(self.profile_dir) or _profile_owner_pid(self.profile_dir) != os.getpid():
            raise RuntimeError("The GST login browser profile could not be verified.")

        await wait_for_owned_endpoint(self.process, self.port)
        endpoint = f"http://127.0.0.1:{self.port}"
        playwright = await async_playwright().start()
        try:
            browser = await playwright.chromium.connect_over_cdp(endpoint, timeout=15000)
            if not browser.is_connected() or self.process.poll() is not None:
                raise RuntimeError("The GST login browser stopped during adoption.")
            if not browser.contexts or not browser.contexts[0].pages:
                raise RuntimeError("The GST login browser page is unavailable for adoption.")
            handle = AsyncCdpBrowserHandle(
                playwright=playwright,
                browser=browser,
                process=self.process,
                profile_dir=self.profile_dir,
                owns_playwright=True,
            )
            self._adoption_handle = handle
            return handle
        except Exception:
            await playwright.stop()
            raise

    def release_adoption(self, handle: AsyncCdpBrowserHandle) -> None:
        """Transfer the verified browser process/profile to the accepting session."""
        if handle is not self._adoption_handle:
            raise RuntimeError("The GST login browser adoption handle does not belong to this bridge.")
        if (
            handle.process is not self.process
            or handle.profile_dir != self.profile_dir
            or not handle.browser.is_connected()
            or handle.process.poll() is not None
            or not _is_safe_profile_directory(handle.profile_dir)
            or _profile_owner_pid(handle.profile_dir) != os.getpid()
        ):
            raise RuntimeError("The GST login browser ownership could not be verified.")
        self._adoption_handle = None
        self.process = None
        self.profile_dir = None
        self.port = None

    async def open_login_page(self) -> None:
        playwright, _browser, page = await self._connect()
        try:
            await page.goto(GST_HOME_URL, wait_until="domcontentloaded", timeout=30000)
            try:
                await page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            if "services.gst.gov.in/services/login" not in str(page.url).lower():
                try:
                    await dismiss_portal_popups(page)
                    await page.click('text="Login"', timeout=10000)
                    await page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception as exc:
                    logger.warning("CDP login bridge could not click Login: {}", exc)
                    try:
                        await page.goto(GST_LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
                        await page.locator('input[placeholder="Enter Username"]').first.wait_for(
                            state="visible", timeout=10000
                        )
                    except Exception as fallback_exc:
                        try:
                            await page.goto(GST_HOME_URL, wait_until="domcontentloaded", timeout=30000)
                        except Exception:
                            pass
                        raise RuntimeError(
                            "GST direct login fallback did not load the login form; returned to GST home."
                        ) from fallback_exc
        finally:
            await playwright.stop()

    async def import_session(self) -> bool:
        playwright, browser, page = await self._connect()
        try:
            reason = await detect_portal_failure(page)
            if reason:
                logger.warning("CDP login bridge page still rejected: {}", reason)
                return False
            if await is_password_expired_page(page):
                self.import_error = PASSWORD_EXPIRED_MESSAGE
                return False
            if not looks_authenticated_url(page.url):
                return False
            context = browser.contexts[0]
            state = await context.storage_state()
            self.import_error = ""
            if self.expected_gstin:
                cookies = {
                    str(cookie.get("name")): str(cookie.get("value"))
                    for cookie in state.get("cookies", [])
                    if cookie.get("name") and cookie.get("value")
                }
                actual_gstin, _business_name = await fetch_gstin_from_portal(cookies)
                if str(actual_gstin or "").strip().upper() != self.expected_gstin:
                    logger.warning("CDP login bridge rejected mismatched GSTIN import")
                    self.import_error = "The system-browser login belongs to a different GSTIN. Select the matching client or log in with the selected GSTIN."
                    return False
            self.imported_storage_state = state
            return True
        finally:
            await playwright.stop()

    async def close(self) -> None:
        if self._adoption_handle is not None:
            # Disconnect a pending adopter while the bridge still owns the process.
            handle = self._adoption_handle
            self._adoption_handle = None
            try:
                await handle.playwright.stop()
            except Exception:
                pass
        proc = self.process
        profile = self.profile_dir
        self.process = None
        self.profile_dir = None
        if proc is not None:
            try:
                await asyncio.to_thread(_stop_process_tree, proc)
            except Exception as exc:
                logger.warning("CDP login bridge close failed: {}", exc)
        if profile is not None:
            if not await asyncio.to_thread(_remove_profile, profile):
                from Application.mdlog import log_md
                log_md("WARNING", "System-browser temporary profile cleanup deferred until next startup.")
