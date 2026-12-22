from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
import os
from pathlib import Path
from secrets import token_urlsafe
import shutil
import subprocess
import sys
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from loguru import logger
from Application.path_layout import others_dir
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from Application.browser_core.manual_downloads import (
    MANUAL_DOWNLOAD_DESTINATION_DEFAULT,
    download_file_identity,
    find_unique_save_path,
    normalize_manual_download_destination,
    resolve_auto_save_dir,
    resolve_manual_download_target,
    sanitize_filename,
    system_download_dir,
)
from Application.browser_core.auth_conditions import PortalAuthCondition, PortalAuthRequiredError
from Application.browser_core.login_destination import is_gst_portal_url, select_gst_page
from Application.browser_core.manual_session import ManualSessionBridge
from Application.browser_core.popup import dismiss_portal_popups, install_portal_popup_hooks
from Application.processing.download_io import apply_cdp_download_behavior, apply_default_download_behavior, save_playwright_download

# ── Browser mode constants ─────────────────────────────────────────────────────
BROWSER_MODE_HEADED_AUTOMATED = "headed_automated"
BROWSER_MODE_HEADED_MANUAL = "headed_manual"

GST_SAFE_URL = "https://www.gst.gov.in/"

# ── In-browser sticky banner (headed_automated only) ──────────────────────────
_BANNER_JS = """
(token) => {
    const BANNER_ID = '__auto_session_banner__';
    const previous = document.getElementById(BANNER_ID);
    if (previous) {
        window.removeEventListener('resize', previous.__autoSessionUpdateOffset);
        previous.remove();
    }
    const banner = document.createElement('div');
    banner.id = BANNER_ID;
    banner.style.cssText = [
        'position:fixed','top:0','left:0',
        'width:100vw',
        'box-sizing:border-box',
        'z-index:2147483647',
        'background:#f59e0b',
        'color:#1c1917',
        'font-family:system-ui,sans-serif',
        'font-size:14px',
        'font-weight:600',
        'display:flex',
        'align-items:center',
        'justify-content:space-between',
        'gap:12px',
        'padding:10px 12px 10px 16px',
        'box-shadow:0 2px 8px rgba(0,0,0,0.25)',
        'user-select:none'
    ].join(';');
    const updateOffset = function() {
        document.documentElement.style.marginTop = banner.offsetHeight + 'px';
    };
    banner.__autoSessionUpdateOffset = updateOffset;
    const linkStyle = [
        'display:inline-block',
        'margin:0 3px',
        'padding:2px 8px',
        'border:1px solid rgba(28,25,23,0.38)',
        'border-radius:6px',
        'background:rgba(255,255,255,0.25)',
        'color:inherit',
        'font:inherit',
        'cursor:pointer'
    ].join(';');
    banner.innerHTML = [
        '<span style="flex:1;text-align:center">',
        'Automated downloads are stored in the ',
        '<button type="button" data-banner-folder="app" style="' + linkStyle + '">in-app folders</button>',
        ' On-demand downloads are saved in the ',
        '<button type="button" data-banner-folder="system" style="' + linkStyle + '">Downloads Folder</button>',
        '</span>',
        '<button type="button" aria-label="Close banner" style="flex:0 0 auto;padding:0 8px;border:none;background:transparent;color:inherit;font-size:18px;line-height:1;cursor:pointer">×</button>'
    ].join('');
    banner.querySelectorAll('[data-banner-folder]').forEach(function(btn) {
        btn.addEventListener('click', function(ev) {
            ev.stopPropagation();
            if (ev.isTrusted && window.__openBannerFolder__) {
                window.__openBannerFolder__(btn.getAttribute('data-banner-folder'), token);
            }
        });
    });
    banner.querySelector('[aria-label="Close banner"]').addEventListener('click', function(ev) {
        if (!ev.isTrusted) return;
        ev.stopPropagation();
        if (window.__openBannerFolder__) window.__openBannerFolder__('dismiss', token);
        window.removeEventListener('resize', banner.__autoSessionUpdateOffset);
        banner.remove();
        document.documentElement.style.marginTop = '';
    });
    document.documentElement.appendChild(banner);
    updateOffset();
    window.addEventListener('resize', updateOffset);
}
"""

_REMOVE_BANNER_JS = """
(function removeBanner() {
    const banner = document.getElementById('__auto_session_banner__');
    if (!banner) return;
    window.removeEventListener('resize', banner.__autoSessionUpdateOffset);
    banner.remove();
    document.documentElement.style.marginTop = '';
})();
"""

# ── In-browser switch confirmation overlay ─────────────────────────────────────
_SWITCH_OVERLAY_JS = """
(token) => {
    const OVL_ID = '__mode_switch_overlay__';
    document.getElementById(OVL_ID)?.remove();
    const ovl = document.createElement('div');
    ovl.id = OVL_ID;
    ovl.style.cssText = [
        'position:fixed','top:0','left:0','right:0','bottom:0',
        'z-index:2147483646',
        'background:rgba(0,0,0,0.55)',
        'display:flex','align-items:center','justify-content:center'
    ].join(';');
    const box = document.createElement('div');
    box.style.cssText = [
        'background:#fff','border-radius:12px',
        'padding:32px 40px','max-width:420px',
        'text-align:center','font-family:system-ui,sans-serif'
    ].join(';');
    box.innerHTML = [
        '<p style="font-size:16px;font-weight:600;margin:0 0 8px">Switch to Manual Browser?</p>',
        '<p style="font-size:13px;color:#555;margin:0 0 24px">Your session will be carried over automatically.</p>',
        '<div style="display:flex;gap:12px;justify-content:center">',
        '<button id="__sw_cancel__" style="padding:10px 24px;border-radius:8px;border:1px solid #ccc;background:#f5f5f5;font-size:14px;cursor:pointer">Stay in Auto</button>',
        '<button id="__sw_confirm__" style="padding:10px 24px;border-radius:8px;border:none;background:#f59e0b;font-size:14px;font-weight:600;cursor:pointer">Switch to Manual</button>',
        '</div>'
    ].join('');
    ovl.appendChild(box);
    document.body.appendChild(ovl);
    document.getElementById('__sw_confirm__').onclick = function(ev) {
        if (ev.isTrusted && window.__switchResult__) window.__switchResult__('switch', token);
    };
    document.getElementById('__sw_cancel__').onclick = function(ev) {
        if (ev.isTrusted && window.__switchResult__) window.__switchResult__('stay', token);
    };
}
"""

_REMOVE_OVERLAY_JS = """
(function() {
    var el = document.getElementById('__mode_switch_overlay__');
    if (el) el.remove();
})();
"""


def _normalize_browser_choice(browser_choice: Optional[str], use_system_edge: bool = False) -> str:
    raw = str(browser_choice or "").strip().lower()
    if raw in {"pw", "edge", "chrome"}:
        return raw
    return "edge" if use_system_edge else "pw"


class BrowserSession:
    """Playwright browser lifecycle holder used by GSTDownloader delegation wrappers."""

    def __init__(
        self,
        *,
        download_dir: str,
        username: str,
        password: str,
        persistent_profile_dir: Optional[str] = None,
        captcha_prompt_callback=None,
        browser_choice: Optional[str] = None,
        use_system_edge: bool = False,
        download_notify_callback: Optional[Callable[[str], None]] = None,
        profile_capture_notify_callback: Optional[Callable[[str], None]] = None,
        show_download_banner: bool = True,
        browser_mode: str = BROWSER_MODE_HEADED_AUTOMATED,
        on_mode_switch: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.download_dir = Path(download_dir).expanduser().resolve()
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.username = username
        self.password = password
        self.persistent_profile_dir = Path(persistent_profile_dir).expanduser().resolve() if persistent_profile_dir else None
        self.captcha_prompt_callback = captcha_prompt_callback
        self.browser_choice = _normalize_browser_choice(browser_choice, use_system_edge)
        self.use_system_edge = self.browser_choice == "edge"
        self.download_notify_callback = download_notify_callback
        self.profile_capture_notify_callback = profile_capture_notify_callback
        self.show_download_banner = bool(show_download_banner)

        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._browser_owned_by_session = True

        self._start_lock: asyncio.Lock = asyncio.Lock()
        self._manual_download_capture_enabled = True
        self._cdp_download_dir: Optional[str] = None
        self._manual_download_destination = MANUAL_DOWNLOAD_DESTINATION_DEFAULT
        self._download_owner_mode = "playwright"
        self._manual_download_gstin_folder: Optional[str] = None
        self._manual_download_gstin: Optional[str] = None
        self._manual_download_root: Optional[Path] = None
        self._last_storage_state: Optional[dict[str, Any]] = None
        self._pending_storage_state: Optional[dict[str, Any]] = None

        # ── Browser mode ───────────────────────────────────────────────────────
        self.browser_mode: str = browser_mode
        self.on_mode_switch: Optional[Callable[[str, str], None]] = on_mode_switch
        self._automation_active_count: int = 0   # counts nested automation_scope() callers
        self._switch_prompt_active: bool = False
        self._banner_binding: tuple[Page, str] | None = None
        self._overlay_binding: tuple[Page, str] | None = None
        self._switch_result_registered: bool = False
        self._mode_switching: bool = False

        # ── Manual download capture (banner save flow) ─────────────────────────
        # In headed_automated mode: when the user clicks a download link AND no
        # automation task is running, Playwright intercepts the download.  We
        # capture the temp path here and the frontend polls
        # /api/manual-download/pending to show a Save-As banner.
        # When automation IS running, the existing _handle_manual_download flow
        # takes over and saves into the task folder unchanged.
        #
        # NOTE : the banner Save-As flow is now DISABLED by default
        # (see _on_download below). The new default auto-saves to the OS
        # Downloads folder via _auto_save_user_download and surfaces toasts
        # through the _recent_manual_downloads queue. The state below is kept
        # intact so the old behaviour can be restored by uncommenting one line
        # in _on_download.
        self._pending_manual_download: Optional[dict] = None

        # ── Manual download auto-save (toast notification flow) ───────────────
        # _auto_save_lock + _auto_save_inflight protect filename-collision
        # resolution when the user bursts multiple downloads in quick succession.
        # _recent_manual_downloads is a bounded queue drained by the frontend
        # via GET /api/manual-download/recent.
        self._auto_save_lock: asyncio.Lock = asyncio.Lock()
        self._auto_save_inflight: set[str] = set()
        self._recent_manual_downloads: deque[dict] = deque(maxlen=50)
        self._manual_download_seq: int = 0

        # ── headed_manual mode: native browser subprocess ─────────────────────
        # In headed_manual mode the GST portal runs in a real system Chrome/Edge
        # process — NOT under Playwright.  Downloads are fully OS-owned (native
        # save dialog).  Cookies are bridged via a dedicated user-data-dir.
        self._manual_profile_dir: Path = self._resolve_manual_profile_dir()
        self._manual_bridge = ManualSessionBridge(
            manual_profile_dir=self._manual_profile_dir,
            browser_choice=self.browser_choice,
        )

    def clone_for_page(self, page: Page) -> "BrowserSession":
        clone = self.__class__(
            download_dir=str(self.download_dir),
            username=self.username,
            password=self.password,
            persistent_profile_dir=str(self.persistent_profile_dir) if self.persistent_profile_dir else None,
            captcha_prompt_callback=self.captcha_prompt_callback,
            browser_choice=self.browser_choice,
            use_system_edge=self.use_system_edge,
            download_notify_callback=self.download_notify_callback,
            profile_capture_notify_callback=self.profile_capture_notify_callback,
            show_download_banner=self.show_download_banner,
        )
        clone.playwright = self.playwright
        clone.browser = self.browser
        clone.context = self.context
        clone.page = page
        clone._page_is_borrowed = True
        clone._manual_download_capture_enabled = self._manual_download_capture_enabled
        clone._cdp_download_dir = self._cdp_download_dir
        clone._manual_download_destination = self._manual_download_destination
        clone._download_owner_mode = self._download_owner_mode
        clone._manual_download_gstin_folder = self._manual_download_gstin_folder
        clone._manual_download_gstin = self._manual_download_gstin
        clone._manual_download_root = self._manual_download_root
        return clone

    @staticmethod
    def get_browser_tabs_from_env(default: int = 1) -> int:
        try:
            import os

            raw = os.getenv("GSTR_BROWSER_TABS")
            if raw is None or str(raw).strip() == "":
                return max(1, int(default))
            val = int(str(raw).strip())
            return max(1, val)
        except Exception:
            return max(1, int(default))

    @staticmethod
    def get_tab_worker_timeout_sec_from_env(default: int = 900) -> int:
        try:
            import os

            raw = os.getenv("GSTR_TAB_WORKER_TIMEOUT_SEC")
            if not raw:
                return max(60, int(default))
            return max(60, int(raw.strip()))
        except Exception:
            return max(60, int(default))

    def _schedule_portal_popup_dismiss(self, page: Optional[Page] = None) -> None:
        target = page or self.page
        if not target:
            return
        try:
            asyncio.create_task(dismiss_portal_popups(target))
        except Exception:
            pass

    def _install_portal_popup_hooks(self, page: Optional[Page]) -> None:
        install_portal_popup_hooks(page, self._schedule_portal_popup_dismiss)

    def _live_pages(self) -> list[Page]:
        if not self.context:
            return [self.page] if self.page else []
        try:
            return [page for page in self.context.pages if page is not None]
        except Exception:
            return [self.page] if self.page else []

    async def _apply_download_behavior_to_pages(self, target: Optional[Path]) -> None:
        for page in self._live_pages():
            try:
                if target is None:
                    await apply_default_download_behavior(page)
                else:
                    await apply_cdp_download_behavior(page, target)
            except Exception:
                continue

    def _attach_context_hooks(self) -> None:
        if self.context is None:
            return
        def _on_download(download, page):
            try:
                if self._automation_active_count > 0:
                    asyncio.create_task(self._handle_manual_download(download, download_notify_callback=self.download_notify_callback))
                    return
                # ── OLD BEHAVIOUR (banner-based Save-As modal) ────────────────
                # Surfaces a blocking modal in the React UI that asks the user
                # to pick a save location for every download. Disabled in
                # favour of the auto-save flow below. Uncomment the next line
                # (and comment out the auto-save call) to restore.
                # asyncio.create_task(self._capture_user_download(download))
                # ── NEW BEHAVIOUR (auto-save to OS Downloads folder) ──────────
                asyncio.create_task(self._auto_save_user_download(download, page=page, source_url=page.url))
            except Exception:
                pass

        def _attach_download_hook(page):
            try:
                page.on("download", lambda download: _on_download(download, page))
            except Exception:
                pass

        try:
            def _on_new_page(page):
                try:
                    self._install_portal_popup_hooks(page)
                    _attach_download_hook(page)
                    if self._download_owner_mode == "native":
                        if self._cdp_download_dir:
                            asyncio.create_task(apply_cdp_download_behavior(page, Path(self._cdp_download_dir)))
                        else:
                            asyncio.create_task(apply_default_download_behavior(page))
                    elif self._cdp_download_dir:
                        asyncio.create_task(apply_cdp_download_behavior(page, Path(self._cdp_download_dir)))
                except Exception:
                    pass

            self.context.on("page", _on_new_page)
            for page in self._live_pages():
                _attach_download_hook(page)
        except Exception:
            pass

    @staticmethod
    def _is_placeholder_download_filename(raw_name: Optional[str]) -> bool:
        name = str(raw_name or "").strip()
        if not name:
            return True
        stem = Path(name).stem.strip()
        return not stem or not stem.strip("._- ")

    @staticmethod
    def _download_name_suffix_hint(raw_name: Optional[str], download_url: Optional[str]) -> str:
        name_suffix = Path(str(raw_name or "").strip()).suffix
        if name_suffix:
            return name_suffix
        try:
            parsed = urlparse(str(download_url or "").strip())
            url_suffix = Path(parsed.path).suffix
            if url_suffix:
                return url_suffix
        except Exception:
            pass
        return ".bin"

    async def _resolve_manual_download_filename(self, download, *, download_url: Optional[str] = None) -> str:
        deadline = asyncio.get_event_loop().time() + 8.0
        last_seen = ""
        while asyncio.get_event_loop().time() < deadline:
            candidate = ""
            try:
                candidate = str(download.suggested_filename or "").strip()
            except Exception:
                candidate = ""
            if candidate:
                last_seen = candidate
                if not self._is_placeholder_download_filename(candidate):
                    return candidate
            await asyncio.sleep(0.25)

        suffix = self._download_name_suffix_hint(last_seen, download_url)
        return f"download_{datetime.now().strftime('%Y%m%d_%H%M%S')}{suffix}"

    async def _wait_for_saved_file(self, filepath: Path, *, timeout_sec: float = 5.0) -> bool:
        deadline = asyncio.get_event_loop().time() + max(1.0, float(timeout_sec))
        last_size = -1
        stable_hits = 0
        while asyncio.get_event_loop().time() < deadline:
            try:
                if filepath.exists():
                    current_size = filepath.stat().st_size
                    if current_size > 0:
                        if current_size == last_size:
                            stable_hits += 1
                            if stable_hits >= 2:
                                return True
                        else:
                            stable_hits = 0
                        last_size = current_size
            except Exception:
                pass
            await asyncio.sleep(0.2)
        return filepath.exists()

    async def _open_saved_download(self, filepath: Path) -> None:
        def _open() -> None:
            if os.name == "nt":
                os.startfile(str(filepath))  # type: ignore[attr-defined]
                return
            subprocess.Popen(["xdg-open", str(filepath)])

        await asyncio.to_thread(_open)

    async def _create_browser_context(self, *, accept_downloads: bool) -> BrowserContext:
        launch_channel = {"edge": "msedge", "chrome": "chrome"}.get(self.browser_choice)
        launch_args = [
            "--start-maximized",
            "--disable-pdf-viewer",
            "--disable-features=msPdfOopif",
        ]

        # NOTE: We always use accept_downloads=True for both modes.
        # Playwright will always intercept downloads regardless of what CDP says
        # User-initiated downloads (no automation active) are captured by
        # _capture_user_download() and surfaced to the React banner where the
        # user picks the save location via showSaveFilePicker().

        # Only session-scoped imported/switch storage is reused. Do not blindly
        # load the global gst_session.json across clients/app restarts.
        saved_storage_state = self._pending_storage_state
        self._pending_storage_state = None

        if self.persistent_profile_dir:
            self.persistent_profile_dir.mkdir(parents=True, exist_ok=True)
            pw_kwargs: dict[str, Any] = {
                "user_data_dir": str(self.persistent_profile_dir),
                "headless": False,
                "accept_downloads": accept_downloads,
                "no_viewport": True,
                "args": launch_args,
            }
            if launch_channel:
                pw_kwargs["channel"] = launch_channel
            ctx = await self.playwright.chromium.launch_persistent_context(**pw_kwargs)
        else:
            if self.browser is None or not self.browser.is_connected():
                kwargs: dict[str, Any] = {"headless": False, "args": launch_args}
                if launch_channel:
                    kwargs["channel"] = launch_channel
                self.browser = await self.playwright.chromium.launch(**kwargs)

            ctx_kwargs: dict[str, Any] = {
                "accept_downloads": accept_downloads,
                "no_viewport": True,
            }
            if saved_storage_state:
                ctx_kwargs["storage_state"] = saved_storage_state
            ctx = await self.browser.new_context(**ctx_kwargs)

        # Register expose_binding once per context for mode-switch overlay
        if self.browser_mode == BROWSER_MODE_HEADED_AUTOMATED and not self._switch_result_registered:
            await ctx.expose_binding("__switchResult__", self._on_switch_result)
            await ctx.expose_binding("__openBannerFolder__", self._on_open_banner_folder)
            self._switch_result_registered = True

        return ctx

    async def _recreate_context(self, *, accept_downloads: bool) -> None:
        current_url = ""
        cookies = []
        old_context = self.context
        old_page = self.page
        try:
            if old_page and not old_page.is_closed():
                current_url = str(old_page.url or "").strip()
        except Exception:
            current_url = ""
        try:
            if old_context is not None:
                cookies = await old_context.cookies()
        except Exception:
            cookies = []

        if self.persistent_profile_dir:
            if old_context is not None:
                try:
                    await old_context.close()
                except Exception:
                    pass
            self.context = await self._create_browser_context(accept_downloads=accept_downloads)
            self.browser = None
        else:
            self.context = await self._create_browser_context(accept_downloads=accept_downloads)
            if cookies:
                try:
                    await self.context.add_cookies(cookies)
                except Exception:
                    pass
            if old_context is not None:
                try:
                    await old_context.close()
                except Exception:
                    pass
        pages = self.context.pages
        self.page = pages[-1] if pages else await self.context.new_page()
        self._install_portal_popup_hooks(self.page)
        self._attach_context_hooks()
        if current_url.startswith("http"):
            try:
                await self.page.goto(current_url, wait_until="domcontentloaded", timeout=8000)
            except Exception:
                pass

    async def ensure_playwright_download_mode(self) -> None:
        self._download_owner_mode = "playwright"
        self._manual_download_capture_enabled = True
        if self.context is None:
            return
        await self.restore_default_download_dir()

    async def ensure_native_manual_download_mode(
        self,
        *,
        gstin_folder: Optional[str] = None,
        gstin: Optional[str] = None,
        download_dir: Optional[Path] = None,
    ) -> None:
        self._download_owner_mode = "playwright"
        self._manual_download_capture_enabled = True
        self._manual_download_gstin_folder = gstin_folder
        self._manual_download_gstin = gstin
        self._manual_download_root = Path(download_dir) if download_dir else self.download_dir
        if self.context is None:
            return
        await self.restore_default_download_dir()

    async def configure_manual_downloads(
        self,
        destination: str,
        *,
        gstin_folder: Optional[str] = None,
        gstin: Optional[str] = None,
        download_dir: Optional[Path] = None,
    ) -> None:
        self._manual_download_destination = normalize_manual_download_destination(destination)
        self._manual_download_gstin_folder = gstin_folder
        self._manual_download_gstin = gstin
        self._manual_download_root = Path(download_dir) if download_dir else self.download_dir

    # ── Browser-mode helpers ───────────────────────────────────────────────────

    async def _inject_banner(self, page: Optional[Page]) -> None:
        """Inject sticky amber banner into the page (headed_automated only)."""
        if not self.show_download_banner or not self._is_controlled_portal_page(page):
            return
        if self._banner_binding and self._banner_binding[0] is page:
            return
        binding = (page, token_urlsafe(24))
        self._banner_binding = binding
        try:
            await page.evaluate(_BANNER_JS, binding[1])
        except Exception:
            if self._banner_binding is binding:
                self._banner_binding = None

    async def set_show_download_banner(self, enabled: bool) -> None:
        """Apply the shared warning-banner preference to this live session."""
        self.show_download_banner = bool(enabled)
        if not enabled:
            self._banner_binding = None
        for page in self._live_pages():
            if page.is_closed():
                continue
            try:
                if self.show_download_banner:
                    await self._inject_banner(page)
                else:
                    await page.evaluate(_REMOVE_BANNER_JS)
            except Exception:
                pass

    async def _setup_headed_automated_hooks(self, page: Optional[Page]) -> None:
        """Attach document lifecycle hooks for headed_automated mode.

        Download interception is handled at the context level in _attach_context_hooks
        so that all pages (including pop-ups) are covered and automation_scope() is
        the single flag that decides whether to cancel or let through.
        """
        if not page:
            return

        def on_navigation(frame) -> None:
            if frame is page.main_frame:
                self._clear_browser_controls(page)
                asyncio.create_task(self._inject_banner(page))

        page.on("framenavigated", on_navigation)
        page.on("close", lambda *_: self._clear_browser_controls(page))
        page.on("load", lambda *_: self._inject_banner(page))

    def _clear_browser_controls(self, page: Page | None = None) -> None:
        if page is None or (self._banner_binding and self._banner_binding[0] is page):
            self._banner_binding = None
        if page is None or (self._overlay_binding and self._overlay_binding[0] is page):
            self._overlay_binding = None
            self._switch_prompt_active = False

    def _is_controlled_portal_page(self, page: Page | None) -> bool:
        return bool(page and page is self.page and self.context is not None and page.context is self.context
                    and self.browser_mode == BROWSER_MODE_HEADED_AUTOMATED and not page.is_closed()
                    and is_gst_portal_url(page.url))

    def _valid_binding(self, source: Any, token: str, binding: tuple[Page, str] | None) -> bool:
        if not isinstance(source, dict) or not binding or not isinstance(token, str):
            return False
        page, current_token = binding
        frame = source.get("frame")
        return (token == current_token and source.get("page") is page and self._is_controlled_portal_page(page)
                and source.get("context") is self.context and frame is page.main_frame
                and is_gst_portal_url(frame.url))

    def _on_switch_result(self, source: Any, arg: str = "", token: str = "") -> None:
        """Called by expose_binding when overlay buttons are clicked."""
        if arg not in ("switch", "stay") or not self._valid_binding(source, token, self._overlay_binding):
            return
        self._overlay_binding = None
        self._switch_prompt_active = False
        if arg == "switch":
            task = asyncio.create_task(self.switch_mode(BROWSER_MODE_HEADED_MANUAL))
            task.add_done_callback(self._log_mode_switch_task_result)
        else:
            asyncio.create_task(self._remove_switch_overlay())

    def _on_open_banner_folder(self, source: Any, arg: str = "", token: str = "") -> None:
        if not self.show_download_banner or not self._valid_binding(source, token, self._banner_binding):
            return
        if arg == "dismiss":
            self._banner_binding = None
        elif arg in ("app", "system"):
            asyncio.create_task(self._open_folder(self._resolve_banner_folder_target(arg)))

    def _resolve_banner_folder_target(self, target: str) -> Path:
        if target == "system":
            path = system_download_dir()
        else:
            base_dir = self._manual_download_root or self.download_dir
            folder = str(self._manual_download_gstin_folder or self._manual_download_gstin or "").strip()
            path = Path(base_dir) / folder if folder else Path(base_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    async def _open_folder(self, path: Path) -> None:
        def _open() -> None:
            if os.name == "nt":
                os.startfile(str(path))  # type: ignore[attr-defined]
                return
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, str(path)])

        try:
            await asyncio.to_thread(_open)
        except Exception as exc:
            logger.warning("Could not open requested banner folder: {}", exc)

    def _log_mode_switch_task_result(self, task: asyncio.Task) -> None:
        try:
            task.result()
        except Exception as exc:
            logger.error("Browser mode switch failed: {}", exc)

    async def _remove_switch_overlay(self) -> None:
        if self.page and not self.page.is_closed():
            try:
                await self.page.evaluate(_REMOVE_OVERLAY_JS)
            except Exception:
                pass

    async def _prompt_switch_to_manual(self) -> None:
        """Inject the switch-confirmation overlay (double-trigger guarded)."""
        page = self.page
        if self._switch_prompt_active or not self._is_controlled_portal_page(page):
            return
        self._switch_prompt_active = True
        binding = (page, token_urlsafe(24))
        self._overlay_binding = binding
        try:
            await page.evaluate(_SWITCH_OVERLAY_JS, binding[1])
        except Exception:
            if self._overlay_binding is binding:
                self._overlay_binding = None
                self._switch_prompt_active = False

    # ── automation_scope context manager ──────────────────────────────────────

    @asynccontextmanager
    async def automation_scope(self):
        """Context manager that marks the session as running an automation task.

        While any caller holds this scope the page-level download handler will
        let downloads through instead of cancelling them.  Supports concurrent /
        nested callers via a reference counter so two simultaneous batch jobs don't
        clobber each other's flag.

        Usage (in a route _run body):
            async with downloader._session.automation_scope():
                result = await run_downloads(downloader, job)
        """
        self._automation_active_count += 1
        try:
            yield
        finally:
            self._automation_active_count = max(0, self._automation_active_count - 1)

    async def _cancel_and_prompt(self, download: Any) -> None:
        """Cancel an unexpected user-initiated download and show switch overlay.

        Retained for the amber-banner click flow; not invoked by _on_download
        anymore (banner save flow handles user-initiated downloads instead).
        """
        try:
            await download.cancel()
        except Exception:
            pass
        await self._prompt_switch_to_manual()

    # ── Banner save flow (user-initiated downloads) ─────────────────────────

    async def _capture_user_download(self, download: Any) -> None:
        """Resolve the Playwright temp path and stage it for the React banner.

        Frontend polls GET /api/manual-download/pending — when this dict is
        non-empty, the banner appears with a Save-As button. The button calls
        showSaveFilePicker() (gated on a user gesture) and streams the file
        from GET /api/manual-download/file to the chosen location.
        """
        try:
            temp_path = await download.path()
            if temp_path is None:
                logger.warning("Manual download capture: download.path() returned None")
                return
            suggested = ""
            try:
                suggested = str(download.suggested_filename or "").strip()
            except Exception:
                suggested = ""
            if not suggested:
                suggested = f"download_{datetime.now().strftime('%Y%m%d_%H%M%S')}.bin"
            url = ""
            try:
                url = str(download.url or "").strip()
            except Exception:
                url = ""

            self._pending_manual_download = {
                "temp_path": str(temp_path),
                "filename": suggested,
                "url": url,
                "captured_at": datetime.now().isoformat(timespec="seconds"),
            }
            logger.info("Manual download captured for banner: {}", suggested)
        except Exception as exc:
            logger.warning("Failed to capture manual download: {}", exc)

    def get_pending_manual_download(self) -> Optional[dict]:
        """Read-only accessor used by the /api/manual-download routes."""
        return self._pending_manual_download

    def clear_pending_manual_download(self) -> None:
        """Called by /api/manual-download/dismiss or /save after the user acts on the banner."""
        prev = self._pending_manual_download
        self._pending_manual_download = None
        if prev:
            temp_path = Path(str(prev.get("temp_path") or ""))
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass
            logger.debug("Manual download cleared: {}", prev.get("filename"))

    # ── Auto-save flow (toast notifications) ────────────────────────────────

    async def _auto_save_user_download(self, download: Any, *, page: Page | None = None, source_url: str = "") -> None:
        """Save a user-initiated download to the configured Downloads folder.

        Handles bursty saves (multiple files in quick succession) by serialising
        only the name-reservation step with `_auto_save_lock`; the actual file
        writes run concurrently. Each completion (success OR failure) is queued
        into `_recent_manual_downloads` for the React toast stack to drain.
        """
        download_url: Optional[str] = None
        try:
            download_url = str(download.url or "").strip() or None
        except Exception:
            download_url = None

        suggested = await self._resolve_manual_download_filename(download, download_url=download_url)
        target_dir = resolve_auto_save_dir()

        async with self._auto_save_lock:
            target_path = find_unique_save_path(target_dir, suggested, self._auto_save_inflight)
            self._auto_save_inflight.add(target_path.name)

        try:
            await save_playwright_download(download, target_path, download_url=download_url, page=page or self.page)
            size_bytes: Optional[int] = None
            file_identity = None
            try:
                info = target_path.stat()
                size_bytes = info.st_size
                file_identity = download_file_identity(info)
            except Exception:
                size_bytes = None
            self._enqueue_recent_manual_download(
                filename=target_path.name,
                target_path=str(target_path),
                size=size_bytes,
                status="saved",
                trusted_download=(is_gst_portal_url(source_url)
                                  and is_gst_portal_url((download_url or "").removeprefix("blob:"))),
                file_identity=file_identity,
            )
            logger.info("[AUTO SAVE] Saved manual download → {}", target_path)
            cb = self.download_notify_callback
            try:
                if callable(cb):
                    cb(str(target_path))
            except Exception:
                pass
        except Exception as exc:
            logger.warning("[AUTO SAVE] Failed to save manual download '{}': {}", target_path.name, exc)
            self._enqueue_recent_manual_download(
                filename=target_path.name,
                target_path=str(target_path),
                size=None,
                status="failed",
                error=str(exc),
            )
        finally:
            async with self._auto_save_lock:
                self._auto_save_inflight.discard(target_path.name)

    def _enqueue_recent_manual_download(
        self,
        *,
        filename: str,
        target_path: str,
        size: Optional[int],
        status: str,
        error: Optional[str] = None,
        trusted_download: bool = False,
        file_identity: tuple[int, int, int, int] | None = None,
    ) -> None:
        self._manual_download_seq += 1
        entry = {
            "id": self._manual_download_seq,
            "filename": filename,
            "target_path": target_path,
            "size": size,
            "saved_at": datetime.now().isoformat(timespec="seconds"),
            "status": status,
            "trusted_download": trusted_download,
            "file_identity": file_identity,
        }
        if error:
            entry["error"] = error
        self._recent_manual_downloads.append(entry)

    def get_recent_manual_downloads(self, since_id: int = 0) -> list[dict]:
        """Return entries newer than ``since_id`` (used by polling endpoint)."""
        try:
            cutoff = int(since_id or 0)
        except (TypeError, ValueError):
            cutoff = 0
        return [dict(entry) for entry in self._recent_manual_downloads if int(entry.get("id", 0)) > cutoff]

    def ack_recent_manual_downloads(self, up_to_id: int) -> None:
        """Remove queue entries with id ≤ ``up_to_id`` (called after toast dismiss)."""
        try:
            cutoff = int(up_to_id or 0)
        except (TypeError, ValueError):
            return
        if cutoff <= 0:
            return
        while self._recent_manual_downloads and int(self._recent_manual_downloads[0].get("id", 0)) <= cutoff:
            self._recent_manual_downloads.popleft()

    async def save_session_state(self) -> None:
        """Capture current browser session in memory for this session only."""
        if not self.context or not self.page or self.page.is_closed():
            return
        try:
            state = await self.context.storage_state()
            self._last_storage_state = state
            self._pending_storage_state = state
        except Exception as exc:
            logger.warning("save_session_state failed: {}", exc)

    async def _close_for_mode_switch(self) -> None:
        """Close context + browser but keep Playwright alive for reuse."""
        self._clear_browser_controls()
        for obj in [self.context, self.browser if self._browser_owned_by_session else None]:
            if obj is not None:
                try:
                    await obj.close()
                except Exception:
                    pass
        self.context = None
        self.browser = None
        self.page = None
        self._browser_owned_by_session = True
        self._switch_result_registered = False

    # ── headed_manual subprocess lifecycle ────────────────────────────────

    def _resolve_manual_browser_executable(self) -> Optional[str]:
        return self._manual_bridge._resolve_browser_executable()

    def _resolve_manual_profile_dir(self) -> Path:
        gstin = str(self._manual_download_gstin or "unknown").strip().upper() or "unknown"
        safe_gstin = "".join(ch for ch in gstin if ch.isalnum() or ch in {"-", "_"}) or "unknown"
        browser = _normalize_browser_choice(self.browser_choice, self.use_system_edge)
        from Application.sidecar.temp_cleanup import temp_directory

        from Application.storage_paths import private_directory, checked_path
        root = private_directory(temp_directory("browser-profiles"))
        return checked_path(root, browser, safe_gstin)

    def _refresh_manual_profile_dir(self) -> None:
        profile_dir = self._resolve_manual_profile_dir()
        if profile_dir == self._manual_profile_dir:
            return
        self._manual_profile_dir = profile_dir
        self._manual_bridge = ManualSessionBridge(
            manual_profile_dir=self._manual_profile_dir,
            browser_choice=self.browser_choice,
        )

    def _bootstrap_manual_profile(self) -> None:
        """Write the current session's cookies directly into the manual profile's
        SQLite cookie store so Edge/Chrome opens gst.gov.in already logged in.
        """
        self._refresh_manual_profile_dir()
        self._manual_bridge.bootstrap_profile(self._last_storage_state)

    def _launch_manual_subprocess(self, *, url: str = GST_SAFE_URL) -> None:
        """Spawn the system Chrome/Edge process pointing at the bootstrapped
        manual_profile_dir, opening gst.gov.in.  Playwright is NOT involved.
        """
        self._manual_bridge.launch_subprocess(url=url)
        return

    async def _close_manual_subprocess(self) -> None:
        """Terminate the manual-mode browser subprocess (best-effort)."""
        await self._manual_bridge.close_subprocess()
        return

    async def switch_mode(self, target_mode: str) -> None:
        """Switch between Playwright-controlled (automated) and OS-owned
        subprocess (manual) browser, preserving the GST portal session.

            automated → manual:
                save session → close Playwright entirely → bootstrap manual
                profile dir with cookies → spawn system Chrome/Edge subprocess
                pointed at gst.gov.in.

            manual → automated:
                read cookies back from manual profile → terminate the manual
                subprocess → save merged session → relaunch Playwright fresh
                with the restored session → land on gst.gov.in.
        """
        self._mode_switching = True
        previous_mode = self.browser_mode
        logger.info("Browser mode switch: {} → {}", previous_mode, target_mode)

        # ── 1. Save session + close whichever browser is currently live ──────
        try:
            await self.save_session_state()
        except Exception as exc:
            logger.warning("save_session_state on switch failed: {}", exc)
        await self._close_for_mode_switch()

        # ── 2. Stop Playwright runtime (manual mode runs without it) ─────────
        try:
            if self.playwright is not None:
                await self.playwright.stop()
        except Exception:
            pass
        self.playwright = None

        self.browser_mode = target_mode
        self._switch_prompt_active = False

        # ── 3. Spin up the target environment ────────────────────────────────
        if target_mode == BROWSER_MODE_HEADED_MANUAL:
            # Ensure any previous subprocess is dead and the profile lock released
            # before the SQLite bootstrap writes new cookies into the profile.
            self._refresh_manual_profile_dir()
            await self._close_manual_subprocess()
            await self._manual_bridge.wait_for_profile_unlock()
            self._bootstrap_manual_profile()
            self._launch_manual_subprocess(url=GST_SAFE_URL)
        else:
            # The selected automated engine owns startup after a manual return.
            self.playwright = None
            self.browser = None
            self._browser_owned_by_session = True
            self._cdp_download_dir = None
            await self.start()
            try:
                await self.page.goto(GST_SAFE_URL, wait_until="domcontentloaded", timeout=15000)
            except Exception:
                pass

        self._mode_switching = False
        logger.info("Browser mode switch complete → {}", target_mode)
        if self.on_mode_switch:
            try:
                self.on_mode_switch(previous_mode, target_mode)
            except Exception:
                pass

    async def start(self) -> None:
        """Cold-start the browser in whichever mode is configured."""
        if self.browser_mode == BROWSER_MODE_HEADED_MANUAL:
            self._refresh_manual_profile_dir()
            await self._close_manual_subprocess()
            await self._manual_bridge.wait_for_profile_unlock()
            self._bootstrap_manual_profile()
            self._launch_manual_subprocess(url=GST_SAFE_URL)
            # self.playwright / self.context / self.browser / self.page all stay None
            return

        if self.browser is None:
            self.playwright = await async_playwright().start()
            self._browser_owned_by_session = True
        self._cdp_download_dir = None
        self.context = await self._create_browser_context(accept_downloads=True)
        if self.persistent_profile_dir:
            self.browser = None
        pages = self.context.pages
        self.page = pages[0] if pages else await self.context.new_page()

        self._install_portal_popup_hooks(self.page)
        self._attach_context_hooks()
        await self.restore_default_download_dir()
        await self._setup_headed_automated_hooks(self.page)
        await self._inject_banner(self.page)

    def use_warm_browser_process(self, browser: Browser) -> None:
        self.browser = browser
        self.playwright = None
        self._browser_owned_by_session = False

    async def restore_default_download_dir(self) -> None:
        try:
            if not self.page or not self.context:
                return

            self._cdp_download_dir = None
            try:
                pages = list(self.context.pages) if self.context else [self.page]
            except Exception:
                pages = [self.page]

            for pg in [p for p in pages if p is not None]:
                try:
                    await apply_default_download_behavior(pg)
                except Exception:
                    continue
        except Exception as exc:
            logger.debug(f"Could not restore default download dir: {exc}")

    async def _handle_manual_download(
        self,
        download,
        *,
        download_notify_callback: Optional[Callable[[str], None]] = None,
        gstin_folder: Optional[str] = None,
        gstin: Optional[str] = None,
        download_dir: Optional[Path] = None,
    ) -> None:
        # TODO: Unfinished. Manual portal downloads are still not reliably saving
        # into the client others folder or opening the saved file in live app use.
        try:
            if not getattr(self, "_manual_download_capture_enabled", True):
                return

            target_dir = None
            try:
                if self._cdp_download_dir:
                    target_dir = Path(str(self._cdp_download_dir))
            except Exception:
                target_dir = None

            effective_gstin_folder = gstin_folder or self._manual_download_gstin_folder
            effective_gstin = gstin or self._manual_download_gstin
            base_download_dir = Path(download_dir) if download_dir else (self._manual_download_root or self.download_dir)
            if target_dir is None:
                target_dir = resolve_manual_download_target(
                    base_download_dir=base_download_dir,
                    destination=self._manual_download_destination,
                    gstin_folder=effective_gstin_folder,
                    gstin=effective_gstin,
                ) or base_download_dir

            target_dir.mkdir(parents=True, exist_ok=True)

            download_url = None
            try:
                download_url = download.url
            except Exception:
                download_url = None

            filename = await self._resolve_manual_download_filename(download, download_url=download_url)
            filepath = target_dir / str(filename)
            logger.info(f"[MANUAL DOWNLOAD] Saving '{filename}' to {target_dir}")
            await save_playwright_download(download, filepath, download_url=download_url, page=self.page)
            logger.info(f"[MANUAL DOWNLOAD] Saved successfully: {filepath}")
            if await self._wait_for_saved_file(filepath):
                try:
                    await self._open_saved_download(filepath)
                except Exception as open_exc:
                    logger.warning(f"[MANUAL DOWNLOAD] Could not open saved file: {open_exc}")

            cb = download_notify_callback or self.download_notify_callback
            try:
                if callable(cb):
                    cb(str(filepath))
            except Exception:
                pass
        except Exception as exc:
            logger.warning(f"[MANUAL DOWNLOAD] Failed to save manual download: {exc}")
            cb = download_notify_callback or self.download_notify_callback
            try:
                if callable(cb):
                    cb(f"FAILED: {exc}")
            except Exception:
                pass

    async def stop(self) -> None:
        self._clear_browser_controls()
        if self.browser_mode == BROWSER_MODE_HEADED_AUTOMATED:
            self._last_storage_state = None
            self._pending_storage_state = None
        else:
            await self._close_manual_subprocess()

        try:
            if self.context:
                await self.context.close()
        except Exception:
            pass
        try:
            if self.browser and self._browser_owned_by_session:
                await self.browser.close()
        except Exception:
            pass
        try:
            if self.playwright and self._browser_owned_by_session:
                await self.playwright.stop()
        except Exception:
            pass
        finally:
            self.page = None
            self.context = None
            self.browser = None
            self.playwright = None
            self._browser_owned_by_session = True

    def is_browser_running(self) -> bool:
        # During a mode switch both the old browser and the new one are
        # temporarily absent.  Report running so the frontend does not destroy
        # the session mid-bootstrap.
        if self._mode_switching:
            return True

        if self.browser_mode == BROWSER_MODE_HEADED_MANUAL:
            proc = self._manual_bridge.browser_process
            if proc is None:
                return False
            try:
                return proc.poll() is None
            except Exception:
                return False
        if self.browser is not None:
            try:
                if not self.browser.is_connected():
                    return False
            except Exception:
                return False

        if not self.context:
            return False
        self.page = select_gst_page(
            self.page, self.context, allow_blank=True,
            allow_rebind=not getattr(self, "_page_is_borrowed", False),
        )
        return self.page is not None

    async def extract_cookies(self) -> dict:
        if not self.context:
            raise RuntimeError("No browser context available. Login first.")
        pw_cookies = await self.context.cookies()
        cookies: dict[str, str] = {}
        for cookie in pw_cookies:
            name = cookie.get("name")
            value = cookie.get("value")
            if isinstance(name, str) and isinstance(value, str):
                cookies[name] = value
        return cookies

    async def ensure_browser_started(self) -> bool:
        async with self._start_lock:
            if getattr(self, "_page_is_borrowed", False) and not self.is_browser_running():
                raise PortalAuthRequiredError(
                    PortalAuthCondition.BROWSER_CLOSED,
                    "The GST tab closed. Reconnect to GST and retry.",
                )
            if self.browser and not self.browser.is_connected():
                # Stale handle — reset so we re-launch cleanly
                self.browser = None
                self.context = None
                self.page = None
            if not self.is_browser_running():
                self.page = None
                self.context = None
                if self._browser_owned_by_session:
                    self.browser = None
                    self.playwright = None
                await self.start()
        return True

    async def set_browser_download_dir(
        self,
        path: Optional[str] = None,
        *,
        gstin_folder: Optional[str] = None,
        gstin: Optional[str] = None,
        download_dir: Optional[Path] = None,
    ) -> None:
        if self._download_owner_mode != "playwright":
            await self.ensure_playwright_download_mode()
        if not self.page or not self.context:
            return
        base_download_dir = Path(download_dir) if download_dir else self.download_dir
        if path is None:
            folder = gstin_folder or gstin
            if folder:
                target = others_dir(base_download_dir, folder)
            else:
                target = base_download_dir
        else:
            target = Path(path)
        target.mkdir(parents=True, exist_ok=True)
        self._cdp_download_dir = str(target)
        try:
            try:
                pages = list(self.context.pages) if self.context else [self.page]
            except Exception:
                pages = [self.page]

            for pg in [p for p in pages if p is not None]:
                try:
                    await apply_cdp_download_behavior(pg, target)
                except Exception:
                    continue

            logger.info(f"Chromium-family download dir set to {target}")
        except Exception as exc:
            logger.warning(f"Could not set Chromium download dir via CDP: {exc}")
