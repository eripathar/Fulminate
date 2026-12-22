from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Optional

from loguru import logger
from playwright.async_api import Browser, Playwright, async_playwright

from Application.browser_core.cdp_runtime import AsyncCdpBrowserHandle, launch_async_cdp_browser
from Application.browser_core.gst_engine import gst_uses_cdp

VALID_BROWSER_CHOICES = {"pw", "edge", "chrome"}
PREWARM_HEALTH_CHECK_SECONDS = 30.0


def normalize_browser_choice(raw_value: str, use_system_edge: bool = False) -> str:
    value = str(raw_value or "").strip().lower()
    if value in VALID_BROWSER_CHOICES:
        return value
    return "edge" if use_system_edge else "pw"


def packaged_runtime_enabled() -> bool:
    return bool(str(os.environ.get("FULMINATE_APP_ROOT", "") or "").strip())


def _candidate_playwright_roots() -> list[Path]:
    # 1. Explicit env override wins unconditionally.
    envroot = str(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "") or "").strip()
    if envroot:
        return [Path(envroot).expanduser()]

    roots: list[Path] = []

    # 2. Packaged app: check the bundled playwright-browsers folder first.
    approot = str(os.environ.get("FULMINATE_APP_ROOT", "") or "").strip()
    if approot:
        roots.append(Path(approot).expanduser() / "playwright-browsers")

    # 3. ALWAYS also check the user-level ms-playwright cache.
    #    This covers dev runs AND packaged installs where the user already
    #    has Playwright installed via `playwright install chromium`.
    localappdata = str(os.environ.get("LOCALAPPDATA", "") or "").strip()
    if localappdata:
        roots.append(Path(localappdata) / "ms-playwright")

    # Deduplicate while preserving order.
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root.resolve()) if root.exists() else str(root)
        if key in seen:
            continue
        seen.add(key)
        unique.append(root)
    return unique


def _contains_chromium_payload(root: Path) -> bool:
    if not root.exists() or not root.is_dir():
        return False

    headed_available = False
    for candidate in root.glob("chromium-*"):
        if (candidate / "chrome-win" / "chrome.exe").is_file():
            headed_available = True
            break

    headless_available = any(
        (candidate / "chrome-win" / "headless_shell.exe").is_file()
        for candidate in root.glob("chromium_headless_shell-*")
    )
    return headed_available and headless_available


def playwright_chromium_available() -> bool:
    return any(_contains_chromium_payload(root) for root in _candidate_playwright_roots())


def system_edge_available() -> bool:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LocalAppData", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    return any(candidate.is_file() for candidate in candidates if str(candidate))


def system_chrome_available() -> bool:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LocalAppData", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    return any(candidate.is_file() for candidate in candidates if str(candidate))


def _browser_choice_available(browser_choice: str) -> bool:
    if browser_choice == "pw":
        return playwright_chromium_available()
    if browser_choice == "edge":
        return system_edge_available()
    if browser_choice == "chrome":
        return system_chrome_available()
    return False


def build_browser_runtime_missing_message() -> str:
    return (
        "Fulminate could not start a browser for portal automation. "
        "Playwright Chromium is missing, and no supported system browser was found. "
        "Install Microsoft Edge or Google Chrome, or download Playwright Chromium from Settings."
    )


def _packaged_browser_unavailable_message(browser_choice: str) -> str:
    if browser_choice == "pw":
        return (
            "Fulminate could not start browser automation because bundled Playwright Chromium is missing from this portable app folder. "
            "Restore the packaged browser runtime and relaunch Fulminate."
        )
    browser_label = "Microsoft Edge" if browser_choice == "edge" else "Google Chrome"
    return (
        f"Fulminate could not start {browser_label} for portal automation. "
        "Install that browser or switch the browser setting. Packaged mode will not silently switch browsers."
    )


def resolve_browser_runtime_choice(
    requested_browser_choice: str,
    use_system_edge: bool = False,
) -> tuple[str, bool]:
    requested = normalize_browser_choice(requested_browser_choice, use_system_edge)
    if _browser_choice_available(requested):
        return requested, requested == "edge"

    if packaged_runtime_enabled():
        if requested == "edge" and playwright_chromium_available():
            logger.warning("Packaged system Edge is unavailable; using bundled Playwright Chromium")
            return "pw", False
        logger.error(f"Packaged browser runtime refused automatic fallback for requested browser '{requested}'")
        raise RuntimeError(_packaged_browser_unavailable_message(requested))

    for fallback in ("edge", "chrome", "pw"):
        if fallback == requested:
            continue
        if _browser_choice_available(fallback):
            return fallback, fallback == "edge"

    raise RuntimeError(build_browser_runtime_missing_message())


class BrowserPrewarmManager:
    """Owns one hidden browser process used to speed up future GST contexts."""

    def __init__(self) -> None:
        self._enabled = False
        self._browser_choice = "pw"
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._cdp_handle: Optional[AsyncCdpBrowserHandle] = None
        self._warm_handles: list[tuple[Browser, Playwright]] = []
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._ensure_task: Optional[asyncio.Task] = None

    def _lock_for_current_loop(self) -> asyncio.Lock:
        """Return a lock owned by the active sidecar event loop.

        The manager is a module singleton, while tests can create and tear down
        multiple sidecar lifespans in separate event loops. asyncio locks cannot
        be reused across those loops.
        """
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    def get_live_browser(self, browser_choice: str) -> Optional[Browser]:
        if gst_uses_cdp():
            return None
        requested = normalize_browser_choice(browser_choice)
        if not self._enabled or requested != self._browser_choice:
            return None
        browser = self._browser
        if browser is None:
            self._schedule_relaunch()
            return None
        try:
            if browser.is_connected():
                return browser
        except Exception:
            pass
        self._schedule_relaunch()
        return None

    def get_live_cdp_handle(self, browser_choice: str) -> Optional[AsyncCdpBrowserHandle]:
        if not gst_uses_cdp() or not self._enabled or normalize_browser_choice(browser_choice) != self._browser_choice:
            return None
        handle = self._cdp_handle
        if handle is None or not handle.browser.is_connected():
            self._schedule_relaunch()
            return None
        return handle

    async def configure(self, *, enabled: bool, browser_choice: str) -> None:
        requested = normalize_browser_choice(browser_choice)
        async with self._lock_for_current_loop():
            changed = requested != self._browser_choice
            self._enabled = bool(enabled)
            self._browser_choice = requested
            if not self._enabled:
                await self._close_locked()
                self._cancel_monitor_locked()
                return
            if changed:
                await self._close_locked()
            self._ensure_monitor_locked()
        self._schedule_relaunch()

    async def shutdown(self) -> None:
        async with self._lock_for_current_loop():
            self._enabled = False
            self._cancel_monitor_locked()
            await self._close_locked()

    def _schedule_relaunch(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._ensure_task is not None and not self._ensure_task.done():
            return
        self._ensure_task = loop.create_task(self._ensure_running_task())

    async def _ensure_running_task(self) -> None:
        try:
            await self.ensure_running()
        finally:
            if asyncio.current_task() is self._ensure_task:
                self._ensure_task = None

    async def ensure_running(self) -> None:
        async with self._lock_for_current_loop():
            if not self._enabled:
                return
            if gst_uses_cdp():
                if self._cdp_handle is not None and self._cdp_handle.browser.is_connected():
                    return
                await self._close_cdp_locked()
                try:
                    self._playwright = self._playwright or await async_playwright().start()
                    self._cdp_handle = await launch_async_cdp_browser(
                        self._playwright,
                        browser_choice=self._browser_choice,
                        headless=False,
                        args=["--start-maximized", "--disable-pdf-viewer", "--disable-features=msPdfOopif"],
                        owns_playwright=False,
                        startup_window=False,
                    )
                    logger.info("Warm GST CDP browser process ready ({})", self._browser_choice)
                except Exception as exc:
                    logger.warning("Warm GST CDP browser launch failed for {}: {}", self._browser_choice, exc)
                    await self._close_locked()
                return
            if self._browser is not None:
                try:
                    if self._browser.is_connected():
                        return
                except Exception:
                    pass
                await self._close_browser_locked()

            try:
                self._playwright = self._playwright or await async_playwright().start()
                self._browser = await self._launch_browser_locked()
                self._warm_handles.append((self._browser, self._playwright))
                logger.info("Warm GST browser process ready ({})", self._browser_choice)
            except Exception as exc:
                logger.warning("Warm GST browser launch failed for {}: {}", self._browser_choice, exc)
                await self._close_locked()

    async def _launch_browser_locked(self) -> Browser:
        launch_channel = {"edge": "msedge", "chrome": "chrome"}.get(self._browser_choice)
        launch_args = [
            "--start-maximized",
            "--disable-pdf-viewer",
            "--disable-features=msPdfOopif",
        ]
        kwargs: dict[str, object] = {
            "headless": False,
            "args": launch_args,
        }
        if launch_channel:
            kwargs["channel"] = launch_channel
        return await self._playwright.chromium.launch(**kwargs)  # type: ignore[union-attr]

    def _ensure_monitor_locked(self) -> None:
        if self._monitor_task is not None and not self._monitor_task.done():
            return
        self._monitor_task = asyncio.create_task(self._monitor())

    def _cancel_monitor_locked(self) -> None:
        task = self._monitor_task
        self._monitor_task = None
        if task is not None and not task.done():
            task.cancel()

    def _remove_warm_handle(self, browser: Browser, playwright: Playwright) -> None:
        self._warm_handles = [
            (stored_browser, stored_playwright)
            for stored_browser, stored_playwright in self._warm_handles
            if stored_browser is not browser or stored_playwright is not playwright
        ]

    async def _monitor(self) -> None:
        try:
            while self._enabled:
                await asyncio.sleep(PREWARM_HEALTH_CHECK_SECONDS)
                await self.ensure_running()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Warm GST browser monitor stopped: {}", exc)

    async def _close_browser_locked(self) -> None:
        browser = self._browser
        playwright = self._playwright
        self._browser = None
        if browser is not None:
            if playwright is not None:
                self._remove_warm_handle(browser, playwright)
            try:
                await browser.close()
            except Exception:
                pass

    async def _close_cdp_locked(self) -> None:
        handle = self._cdp_handle
        self._cdp_handle = None
        if handle is not None:
            await handle.close()

    async def _close_locked(self) -> None:
        await self._close_cdp_locked()
        handles = list(self._warm_handles)
        if self._browser is not None and self._playwright is not None:
            if not any(browser is self._browser and playwright is self._playwright for browser, playwright in handles):
                handles.append((self._browser, self._playwright))
        self._warm_handles = []
        self._browser = None
        playwright = self._playwright
        self._playwright = None
        seen_playwrights: set[int] = set()
        for browser, handle_playwright in handles:
            try:
                await browser.close()
            except Exception:
                pass
            seen_playwrights.add(id(handle_playwright))
            try:
                await handle_playwright.stop()
            except Exception:
                pass
        if playwright is not None and id(playwright) not in seen_playwrights:
            try:
                await playwright.stop()
            except Exception:
                pass


_PREWARM_MANAGER = BrowserPrewarmManager()


def get_browser_prewarm_manager() -> BrowserPrewarmManager:
    return _PREWARM_MANAGER
