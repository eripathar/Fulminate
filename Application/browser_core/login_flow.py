from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlsplit

from loguru import logger
from playwright.async_api import Page

from Application.browser_core.login_common import (
    GSTAutomationRejectedError,
    GSTScheduledDowntimeError,
    WrongPasswordError,
    scheduled_downtime_message_from_current_page,
)
from Application.browser_core.login_detection import (
    check_wrong_password,
    is_password_expired_page,
    looks_authenticated_url,
    get_login_page_state,
    wait_for_login_result,
)
from Application.browser_core.auth_conditions import (
    PASSWORD_EXPIRED_USER_MESSAGE,
    PortalAuthCondition,
    PortalAuthRequiredError,
)
from Application.browser_core.login_destination import require_login_destination, trusted_login_destination
from Application.browser_core.popup import dismiss_portal_popups
from Application.browser_core.portal_health import detect_portal_failure, safe_goto

GST_HOME_URL = "https://www.gst.gov.in/"
GST_DIRECT_LOGIN_URL = "https://services.gst.gov.in/services/login"
LOGIN_REJECTION_RECOVERY_ATTEMPTS = 2
HOME_LOGIN_ACTION_TIMEOUT_MS = 5000
LOGIN_FORM_READY_TIMEOUT_MS = 25000
LOGIN_FORM_POLL_INTERVAL_SECONDS = 0.25
CAPTCHA_KEY_DELAY_MS = 40


_check_wrong_password = check_wrong_password


_looks_authenticated_url = looks_authenticated_url


async def _submit_captcha(page: Page, value: str) -> bool:
    for target in [page, *(frame for frame in page.frames if frame != page.main_frame)]:
        frame = None if target is page else target
        if not trusted_login_destination(page, frame):
            continue
        field = target.locator("#captcha:visible").first
        if not await field.is_visible():
            continue
        require_login_destination(page, frame)
        await field.fill("", timeout=3000)
        require_login_destination(page, frame)
        # GST clears its CAPTCHA validation error on keydown, not input.
        await field.press_sequentially(value, delay=CAPTCHA_KEY_DELAY_MS, timeout=3000)
        captcha_error_cleared = False

        def observe_captcha(has_error: bool) -> None:
            nonlocal captcha_error_cleared
            captcha_error_cleared = not has_error

        await get_login_page_state(page, observe_captcha=observe_captcha)
        require_login_destination(page, frame)
        await target.get_by_role("button", name="Login", exact=True).click(timeout=5000)
        return captcha_error_cleared
    raise RuntimeError("GST CAPTCHA form is not ready on the trusted portal.")


async def perform_login(
    page: Optional[Page],
    username: str,
    password: str,
    captcha_prompt_callback: Optional[Callable[[], Awaitable[bool]]],
    interaction: Any | None = None,
    observer: Any | None = None,
) -> None:
    if not page:
        raise RuntimeError("Browser not started. Call start() first.")
    if not username or not password:
        raise RuntimeError("Username and password must be provided for automatic login")

    logger.info("Navigating to login page...")

    downtime_msg = await scheduled_downtime_message_from_current_page(page)
    if downtime_msg:
        raise GSTScheduledDowntimeError(downtime_msg)

    username_selectors = [
        'input[placeholder="Enter Username"]',
        'input[name="user_name"]',
        'input[id="username"]',
        'input[type="text"]',
    ]
    password_selectors = [
        'input[placeholder="Enter Password"]',
        'input[name="user_pass"]',
        'input[id="user_pass"]',
        'input[type="password"]',
    ]

    rejection_seen = False

    async def _page_failure():
        nonlocal rejection_seen
        reason = await detect_portal_failure(page)
        rejection_seen |= reason == "gst portal URL rejected page"
        return reason

    async def _wait_for_login_form(max_wait_ms: int = LOGIN_FORM_READY_TIMEOUT_MS) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max_wait_ms / 1000.0
        while loop.time() < deadline:
            if await _page_failure():
                return False
            for frame in [page, *(frm for frm in page.frames if frm != page.main_frame)]:
                if not trusted_login_destination(page, None if frame is page else frame):
                    continue
                ready = True
                for selectors in (username_selectors, password_selectors):
                    field_ready = False
                    for selector in selectors:
                        remaining_ms = int((deadline - loop.time()) * 1000)
                        if remaining_ms <= 0:
                            return False
                        try:
                            field = frame.locator(f"{selector}:visible").first
                            if not await field.is_visible() or not await field.is_editable():
                                continue
                            await field.click(trial=True, timeout=min(1200, remaining_ms))
                            field_ready = True
                            break
                        except Exception:
                            continue
                    ready = ready and field_ready
                if ready:
                    return not await _page_failure()
            await asyncio.sleep(LOGIN_FORM_POLL_INTERVAL_SECONDS)
        return False

    async def _fill_field(selectors: list[str], value: str, field_name: str) -> str:
        for selector in selectors:
            require_login_destination(page)
            try:
                await page.locator(f"{selector}:visible").first.fill(value, timeout=7000)
                logger.info(f"{field_name} filled using selector: {selector}")
                return selector
            except Exception as exc:
                logger.debug("Credential field unavailable: {}", type(exc).__name__)
        for frm in page.frames:
            if frm == page.main_frame:
                continue
            for selector in selectors:
                if not trusted_login_destination(page, frm):
                    continue
                try:
                    await frm.locator(f"{selector}:visible").first.fill(value, timeout=7000)
                    logger.info(f"{field_name} filled in iframe using selector: {selector}")
                    return selector
                except Exception as exc:
                    logger.debug("Credential iframe field unavailable: {}", type(exc).__name__)
        raise RuntimeError(f"Could not find {field_name.lower()} field")

    async def _settle_after_login_click(timeout_ms: int = 4000) -> None:
        try:
            await page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception as exc:
            logger.debug(f"Login page networkidle did not settle: {type(exc).__name__}")
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
            except Exception:
                logger.debug("Login navigation will be verified through form readiness")
        try:
            await dismiss_portal_popups(page)
        except Exception:
            pass

    async def _recover_to_gst_home() -> None:
        await safe_goto(
            SimpleNamespace(page=page, gst_home_url=GST_HOME_URL),
            GST_HOME_URL,
            wait_for="domcontentloaded",
            timeout_ms=8000,
            retries=0,
        )

    async def _open_direct_login_page() -> bool:
        """Use the sole approved direct portal route after home Login is unavailable."""
        try:
            await safe_goto(
                SimpleNamespace(page=page, gst_home_url=GST_HOME_URL),
                GST_DIRECT_LOGIN_URL,
                retries=0,
                wait_for="domcontentloaded",
                timeout_ms=8000,
            )
        except Exception as exc:
            logger.warning(f"GST direct login fallback could not open: {type(exc).__name__}")
            await _page_failure()
            await _recover_to_gst_home()
            return False

        if await _wait_for_login_form(max_wait_ms=HOME_LOGIN_ACTION_TIMEOUT_MS):
            logger.info("GST direct login fallback loaded the login form")
            return True

        logger.warning("GST direct login fallback did not expose the login form")
        await _recover_to_gst_home()
        return False

    async def _click_home_login_entry() -> None:
        # GST's home-page updates dialog is an image-only modal. It intercepts
        # the Login control, so it has to be dismissed before attempting the
        # click (not only after a successful click).
        try:
            await dismiss_portal_popups(page)
        except Exception:
            pass

        selectors = ('text="Login"', 'a:has-text("Login")', 'button:has-text("Login")', '[href*="login"]')
        deadline = asyncio.get_event_loop().time() + (HOME_LOGIN_ACTION_TIMEOUT_MS / 1000.0)
        last_error: Exception | None = None
        for selector in selectors:
            remaining_ms = int((deadline - asyncio.get_event_loop().time()) * 1000)
            if remaining_ms <= 0:
                break
            try:
                await page.click(selector, timeout=remaining_ms)
                await _settle_after_login_click()
                return
            except Exception as exc:
                last_error = exc
        raise RuntimeError(f"Could not find a clickable home-page Login control: {last_error}")

    async def _click_login_entry() -> None:
        for attempt in range(LOGIN_REJECTION_RECOVERY_ATTEMPTS + 1):
            try:
                await _click_home_login_entry()
            except Exception as exc:
                logger.warning("GST home-page Login was not clickable within the configured deadline")
                if await _open_direct_login_page():
                    return
                raise GSTAutomationRejectedError(
                    "Logged out for good. GST login did not load; please log in again.", portal_rejected=rejection_seen
                ) from exc
            downtime_msg = await scheduled_downtime_message_from_current_page(page)
            if downtime_msg:
                raise GSTScheduledDowntimeError(downtime_msg)
            if await _wait_for_login_form():
                return
            logger.warning("GST login page was rejected or not ready; recovering through GST home")
            if attempt >= LOGIN_REJECTION_RECOVERY_ATTEMPTS:
                raise GSTAutomationRejectedError(
                    "Logged out for good. GST login remained rejected or incomplete; please log in again.", portal_rejected=rejection_seen
                )
            await _recover_to_gst_home()

    if not (trusted_login_destination(page) and await _wait_for_login_form(max_wait_ms=HOME_LOGIN_ACTION_TIMEOUT_MS)):
        await _click_login_entry()
    downtime_msg = await scheduled_downtime_message_from_current_page(page)
    if downtime_msg:
        raise GSTScheduledDowntimeError(downtime_msg)

    logger.info("Filling username and password...")

    pending_requests: set[Any] = set()

    def _request_started(request: Any) -> None:
        if request.method == "POST" and urlsplit(request.url).hostname == "services.gst.gov.in":
            pending_requests.add(request)

    def _request_finished(request: Any) -> None:
        pending_requests.discard(request)

    page.on("request", _request_started)
    page.on("requestfinished", _request_finished)
    page.on("requestfailed", _request_finished)
    try:
        await _fill_field(username_selectors, username, "Username")
        await _fill_field(password_selectors, password, "Password")

        logger.info("Username and password filled successfully!")

        login_detected = False
        captcha_image_selectors = ['#imgCaptcha', 'img[id*="captcha"]', 'img[src*="captcha"]']

        async def _refresh_captcha_image() -> bool:
            refresh_selectors = [
                '#imgRefreshCaptcha',
                '#captchaRefresh',
                'button[id*="captcha"][id*="refresh"]',
                'a[id*="captcha"][id*="refresh"]',
                '[aria-label*="Refresh Captcha"]',
                '[title*="Refresh Captcha"]',
            ]
            for sel in refresh_selectors:
                try:
                    await page.click(sel, timeout=1500)
                    await asyncio.sleep(0.8)
                    logger.info(f"Captcha refreshed using selector: {sel}")
                    return True
                except Exception:
                    continue
            for sel in captcha_image_selectors:
                try:
                    await page.click(sel, timeout=1500)
                    await asyncio.sleep(0.8)
                    logger.info(f"Captcha refreshed by clicking image selector: {sel}")
                    return True
                except Exception:
                    continue
            logger.warning("Could not trigger captcha refresh")
            return False

        if interaction is not None:
            login_detected = await interaction.complete_login(
                page,
                image_selectors=captcha_image_selectors,
                refill_password=lambda: _fill_field(password_selectors, password, "Password"),
                refresh=_refresh_captcha_image,
                submit=lambda value: _submit_captcha(page, value),
                wait_result=lambda previous: wait_for_login_result(
                    page, submission_pending=lambda: bool(pending_requests), previous_result=previous
                ),
                get_state=lambda: get_login_page_state(page),
            )
        if not login_detected:
            logger.info("Manual CAPTCHA required.")
            require_login_destination(page)
            for selector in password_selectors:
                try:
                    await page.locator(f"{selector}:visible").first.fill(password, timeout=3000)
                    break
                except Exception:
                    continue
            try:
                await page.keyboard.press("Tab")
            except Exception:
                pass
            manual_attempt = await observer.manual_started(page, captcha_image_selectors) if observer else None
            logger.info("Please solve the captcha and click Login in the browser...")
            proceed = await captcha_prompt_callback() if captcha_prompt_callback else True
            if not proceed:
                if observer:
                    observer.manual_finished(manual_attempt, "not_submitted", reason="manual_cancelled")
                raise RuntimeError("Manual captcha was cancelled by user")
            outcome = await wait_for_login_result(page, timeout_seconds=40.0, submission_pending=lambda: bool(pending_requests))
            login_detected = outcome == "authenticated"
            if login_detected:
                if observer:
                    observer.manual_finished(manual_attempt, "accepted")
                logger.info("Manual portal login confirmed")
            if not login_detected:
                if observer:
                    observer.manual_finished(manual_attempt, "unknown_failure", reason="login_timeout")
                logger.error("Login not detected within the monitoring period.")
                raise Exception("Login timeout - user did not complete login within expected timeframe")
        logger.info("Login confirmed! Proceeding...")
        await asyncio.sleep(0.5)
        logger.info("Login completed successfully!")
    except (GSTAutomationRejectedError, GSTScheduledDowntimeError, WrongPasswordError, PortalAuthRequiredError):
        raise
    except Exception as exc:
        if observer and "manual_attempt" in locals():
            observer.manual_finished(manual_attempt, "unknown_failure", reason=type(exc).__name__)
        logger.error("Login process failed: {}", type(exc).__name__)
        safe_messages = {
            "GST login response is still pending. Check the browser before retrying.",
            "Manual captcha was cancelled by user", "Portal browser is closed.",
            "Login timeout - user did not complete login within expected timeframe",
            "Could not find username field", "Could not find password field",
            "GST CAPTCHA form is not ready on the trusted portal.",
        }
        message = str(exc) if str(exc) in safe_messages else "GST login could not be confirmed. Check the browser and try again."
        raise RuntimeError(message) from exc
    finally:
        if interaction:
            try:
                interaction.close()
            except Exception:
                pass
        page.remove_listener("request", _request_started)
        page.remove_listener("requestfinished", _request_finished)
        page.remove_listener("requestfailed", _request_finished)
