from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable, Optional, Tuple

from loguru import logger
from playwright.async_api import BrowserContext, Page

from Application.browser_core.login_common import (
    GSTAutomationRejectedError,
    GSTScheduledDowntimeError,
    WrongPasswordError,
    _normalize_ws,
    _try_parse_downtime_datetime,
    scheduled_downtime_message_from_current_page,
)
from Application.browser_core.login_detection import (
    is_password_expired_page,
    is_authenticated_page,
    looks_authenticated_url as _looks_authenticated_url,
)
from Application.browser_core.auth_conditions import (
    PASSWORD_EXPIRED_USER_MESSAGE,
    PortalAuthCondition,
    PortalAuthRequiredError,
)
from Application.browser_core.popup import dismiss_portal_popups
from Application.browser_core.portal_health import safe_goto, detect_portal_failure
from Application.browser_core.login_destination import is_gst_home_url
from Application.browser_core.gst_session_identity import invalidate_gst_identity

HOME_LOGIN_TRIAL_TIMEOUT_MS = 400


@dataclass
class LoginCoordination:
    """One shared login operation for every page using the same browser session."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    inflight: asyncio.Task[bool] | None = None


def _report_login(report_cb: Callable[[str], None] | None, message: str) -> None:
    if report_cb is None:
        return
    try:
        report_cb(message)
    except Exception:
        logger.debug("Login status callback failed")


async def _check_then_login(
    downloader: Any,
    *,
    require_running_browser: bool,
    report_cb: Callable[[str], None] | None,
) -> bool:
    is_running = getattr(downloader, "is_browser_running", None)
    browser_running = bool(is_running()) if callable(is_running) else bool(getattr(downloader, "page", None))
    if require_running_browser and not browser_running:
        raise RuntimeError("Portal browser is closed. Start login again before continuing.")

    if not browser_running:
        await downloader.ensure_browser_started()

    page = getattr(downloader, "page", None)
    if page is None or "gst.gov.in" not in str(getattr(page, "url", "") or "").lower():
        await downloader.navigate_to_gst_portal()

    if await is_password_expired_page(getattr(downloader, "page", None)):
        raise PortalAuthRequiredError(
            PortalAuthCondition.PASSWORD_EXPIRED,
            PASSWORD_EXPIRED_USER_MESSAGE,
        )

    if not await downloader.check_login_status():
        _report_login(report_cb, "Already logged in")
        return False

    if not str(getattr(downloader, "username", "") or "").strip() or not str(
        getattr(downloader, "password", "") or ""
    ):
        raise PortalAuthRequiredError(
            PortalAuthCondition.LOGIN_REQUIRED,
            "The GST session ended. Reconnect to GST and retry the remaining downloads.",
        )

    _report_login(report_cb, "Logging in...")
    await downloader.perform_login()
    await asyncio.sleep(0.3)
    return True


async def _run_coordinated_login(
    downloader: Any,
    coordination: LoginCoordination,
    *,
    require_running_browser: bool,
    report_cb: Callable[[str], None] | None,
) -> bool:
    try:
        result = await _check_then_login(
            downloader,
            require_running_browser=require_running_browser,
            report_cb=report_cb,
        )
        expected_gstin = str(getattr(downloader, "gstin", "") or "").strip()
        adopted = getattr(getattr(downloader, "_session", None), "_cdp_adopted", False)
        if expected_gstin or adopted:
            from Application.browser_core.gst_session_identity import verify_active_gst_identity
            if adopted:
                downloader._cdp_identity_verified = False
            await verify_active_gst_identity(downloader, expected_gstin)
            if adopted:
                downloader._cdp_identity_verified = True
        return result
    finally:
        current = asyncio.current_task()
        async with coordination.lock:
            if coordination.inflight is current:
                coordination.inflight = None


async def ensure_portal_login(
    downloader: Any,
    *,
    assume_logged_in: bool = False,
    require_running_browser: bool = False,
    report_cb: Callable[[str], None] | None = None,
) -> bool:
    """Coalesce a complete login check and login attempt for one browser session."""

    if getattr(downloader, "_portal_adoption_in_progress", False):
        raise RuntimeError("Wait for system-browser recovery to finish.")
    if assume_logged_in and not getattr(getattr(downloader, "_session", None), "_cdp_adopted", False):
        return False

    coordination = getattr(downloader, "_login_coordination", None)
    if not isinstance(coordination, LoginCoordination):
        coordination = LoginCoordination()
        downloader._login_coordination = coordination

    async with coordination.lock:
        task = coordination.inflight
        if task is None or task.done():
            if str(getattr(downloader, "gstin", "") or "").strip():
                invalidate_gst_identity(downloader)
            task = asyncio.create_task(
                _run_coordinated_login(
                    downloader,
                    coordination,
                    require_running_browser=require_running_browser,
                    report_cb=report_cb,
                )
            )
            coordination.inflight = task

    return await asyncio.shield(task)


async def cancel_portal_login(downloader: Any) -> None:
    """Join both workflow and shielded login before changing browser ownership."""
    outer = getattr(downloader, "_portal_login_task", None)
    coordination = getattr(downloader, "_login_coordination", None)
    inner = getattr(coordination, "inflight", None)
    tasks = {task for task in (outer, inner) if task is not None and task is not asyncio.current_task()}
    for task in tasks:
        if not task.done():
            task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    downloader._portal_login_task = None
    if coordination is not None and getattr(coordination, "inflight", None) is inner:
        coordination.inflight = None


async def check_login_status(page: Optional[Page], gst_home_url: str) -> bool:
    if not page or str(page.url or "") in {"", "about:blank"}:
        return True

    try:
        downtime_msg = await scheduled_downtime_message_from_current_page(page)
        if downtime_msg:
            raise GSTScheduledDowntimeError(downtime_msg)

        current_url = page.url
        if await is_password_expired_page(page):
            logger.info("GST password-expired page detected")
            return True
        # Home cannot establish authentication, even while its controls are loading.
        # A trial only establishes login is required; perform_login still verifies
        # the destination and both fields before entering any credentials.
        on_home = is_gst_home_url(current_url)
        if on_home:
            # The real login click still dismisses popups. Status probes must
            # not race that work (or startup hooks) by closing the same popup.
            if await detect_portal_failure(page):
                return True
            control = page.get_by_role("link", name="Login", exact=True).first
            try:
                if await control.is_visible() and await control.is_enabled():
                    await control.click(trial=True, timeout=HOME_LOGIN_TRIAL_TIMEOUT_MS)
                    return True
            except Exception:
                pass
            return True
        if _looks_authenticated_url(current_url):
            return not await is_authenticated_page(page)

        try:
            await page.wait_for_load_state("networkidle", timeout=1500)
            await dismiss_portal_popups(page)
        except Exception as exc:
            logger.debug(f"Wait for networkidle timed out or failed: {exc}")

        login_selectors = ['text="Login"', 'a:has-text("Login")', '[href*="login"]']
        for selector in login_selectors:
            try:
                login_element = page.locator(selector).first
                if await login_element.is_visible(timeout=500):
                    logger.info(f"Login required - found login element with selector: {selector}")
                    return True
            except Exception:
                continue

        logger.warning("Cannot determine login status clearly, assuming login is needed")
        return True
    except Exception as exc:
        if isinstance(exc, GSTScheduledDowntimeError):
            raise
        logger.warning(f"Error checking login status: {exc}")
        return True


from Application.browser_core.login_flow import perform_login


async def handle_access_denied_error(
    context: Optional[BrowserContext],
    page: Optional[Page],
    gst_home_url: str,
) -> Tuple[Optional[Page], bool]:
    if not context:
        raise RuntimeError("Browser not started")

    logger.info("Access denied detected. Opening new tab...")
    old_page = page
    new_page = await context.new_page()
    if old_page:
        await old_page.close()

    await safe_goto(SimpleNamespace(page=new_page, gst_home_url=gst_home_url), gst_home_url, timeout_ms=12000)
    login_needed = await check_login_status(new_page, gst_home_url)
    return new_page, login_needed
