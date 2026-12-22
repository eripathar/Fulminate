from __future__ import annotations

from typing import Optional

from playwright.async_api import Browser, Page, async_playwright

from Application.browser_core.cdp_runtime import AsyncCdpBrowserHandle, launch_async_cdp_browser
from Application.browser_core.session import BROWSER_MODE_HEADED_MANUAL, BrowserSession


class CdpBrowserSession(BrowserSession):
    """GST automated session using a Chromium process attached through CDP."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._cdp_handle: Optional[AsyncCdpBrowserHandle] = None
        self._cdp_handle_shared = False
        self._cdp_context_shared = False
        self._cdp_adopted = False

    def use_cdp_handle(self, handle: AsyncCdpBrowserHandle) -> None:
        self._cdp_handle = handle
        self._cdp_handle_shared = True
        self.playwright = handle.playwright
        self.browser = handle.browser
        self._browser_owned_by_session = False

    def clone_for_page(self, page: Page) -> "CdpBrowserSession":
        clone = super().clone_for_page(page)
        clone._cdp_handle = self._cdp_handle
        clone._cdp_handle_shared = True
        clone._cdp_context_shared = True
        clone._cdp_adopted = self._cdp_adopted
        clone._browser_owned_by_session = False
        return clone

    async def adopt_cdp_handle(self, handle: AsyncCdpBrowserHandle, page: Page) -> None:
        """Adopt an already-open bridge page without creating a browser context."""
        if self.context is not None or self.page is not None:
            raise RuntimeError("This browser session already has an active page.")
        if not handle.browser.is_connected() or page.is_closed():
            raise RuntimeError("The GST login browser page is no longer available.")
        context = handle.browser.contexts[0] if handle.browser.contexts else None
        if context is None or page not in context.pages:
            raise RuntimeError("The GST login page does not belong to the owned browser context.")

        self._cdp_handle = handle
        self._cdp_handle_shared = False
        self._cdp_context_shared = False
        self.playwright = handle.playwright
        self.browser = handle.browser
        self.context = context
        self.page = page
        self._browser_owned_by_session = False
        self._cdp_download_dir = None
        self._cdp_adopted = True
        try:
            await context.expose_binding("__switchResult__", self._on_switch_result)
            await context.expose_binding("__openBannerFolder__", self._on_open_banner_folder)
            self._switch_result_registered = True
            self._install_portal_popup_hooks(page)
            self._attach_context_hooks()
            await self.restore_default_download_dir()
            await self._setup_headed_automated_hooks(page)
            await self._inject_banner(page)
        except Exception:
            self._cdp_handle = None
            self.playwright = None
            self.browser = None
            self.context = None
            self.page = None
            raise

    async def start(self) -> None:
        if self._cdp_adopted:
            if not self.is_browser_running():
                raise RuntimeError("System browser is closed. Start login again.")
            return
        if self.browser_mode == BROWSER_MODE_HEADED_MANUAL:
            await super().start()
            return
        if self._cdp_handle is None or not self._cdp_handle.browser.is_connected():
            playwright = await async_playwright().start()
            try:
                self._cdp_handle = await launch_async_cdp_browser(
                    playwright,
                    browser_choice=self.browser_choice,
                    headless=False,
                    args=["--start-maximized", "--disable-pdf-viewer", "--disable-features=msPdfOopif"],
                    owns_playwright=True,
                    startup_window=False,
                )
            except Exception:
                await playwright.stop()
                raise
            self._cdp_handle_shared = False
            self.playwright = self._cdp_handle.playwright
            self.browser = self._cdp_handle.browser
            self._browser_owned_by_session = False
        await super().start()

    async def ensure_browser_started(self) -> bool:
        if getattr(self, "_adoption_in_progress", False):
            raise RuntimeError("Wait for system-browser login recovery to finish.")
        if self._cdp_adopted:
            if not self.is_browser_running():
                raise RuntimeError("The GST tab closed. Reconnect to GST and retry.")
            return True
        return await super().ensure_browser_started()

    async def stop(self) -> None:
        self._clear_browser_controls()
        if self.browser_mode == BROWSER_MODE_HEADED_MANUAL:
            await super().stop()
            return
        context = self.context
        page = self.page
        self.context = None
        self.page = None
        self.browser = None
        self.playwright = None
        self._browser_owned_by_session = True
        handle = self._cdp_handle
        if self._cdp_context_shared and page is not None:
            try:
                await page.close()
            except Exception:
                pass
        elif handle is not None and not self._cdp_handle_shared:
            # The handle closes the attached browser/context and its process once.
            await handle.close()
        elif context is not None:
            try:
                await context.close()
            except Exception:
                pass
        self._cdp_handle = None
        self._cdp_handle_shared = False
        self._cdp_context_shared = False

    async def _close_for_mode_switch(self) -> None:
        self._clear_browser_controls()
        if self.browser_mode == BROWSER_MODE_HEADED_MANUAL:
            await super()._close_for_mode_switch()
            return
        if not self._cdp_handle_shared:
            await self.stop()
            self._switch_result_registered = False
            return

        context = self.context
        page = self.page
        self.context = None
        self.page = None
        self.browser = None
        self.playwright = None
        self._browser_owned_by_session = True
        self._switch_result_registered = False
        handle = self._cdp_handle
        if self._cdp_context_shared and page is not None:
            try:
                await page.close()
            except Exception:
                pass
        elif handle is not None and not self._cdp_handle_shared:
            await handle.close()
            self._cdp_handle = None
        elif context is not None:
            try:
                await context.close()
            except Exception:
                pass

    async def restore_default_download_dir(self) -> None:
        """Leave CDP download behavior to Playwright's accepted-download context.

        Browser.setDownloadBehavior cancels the Playwright download artifact on
        a CDP-attached browser. The standard expect_download/save_as path owns
        both automated and manual GST saves instead.
        """
        self._cdp_download_dir = None

    async def set_browser_download_dir(self, path=None, **_kwargs) -> None:
        """Remember the task target without changing Chromium's CDP policy."""
        self._cdp_download_dir = str(path) if path is not None else None
