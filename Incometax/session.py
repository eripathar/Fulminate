from __future__ import annotations

import asyncio
from typing import Callable

from loguru import logger
from playwright.async_api import Page

from Incometax.basic_data import BasicDataDownloadResult, download_basic_data
from Incometax.browser_session import (
    PendingIncomeTaxLogin,
    connect_income_tax_session,
    detach_income_tax_session,
    launch_income_tax_browser,
)
from Incometax.credentials import IncomeTaxCredentials
from Incometax.errors import IncomeTaxStageError, full_exception_detail, safe_exception_detail
from Incometax.human_click import human_click
from Incometax.itrecover import is_efiling_dashboard_url, recover_if_itr_file_return_page
from Incometax.login_steps import select_password_login_if_prompted
from Incometax.models import IncomeTaxBasicDataItem
from Incometax.portal_helpers import continue_until_secure_access, efiling_page_for, ensure_efiling_ready, open_income_tax_login_page
from Incometax.session_cleanup import close_pending_income_tax_session

PORTAL_URL = "https://eportal.incometax.gov.in/iec/foservices/#/login"
LOGIN_URL_FRAGMENT = "/login"
DUAL_LOGIN_TEXT = "Dual Login Detected"
PORTAL_PERMISSION_DENIED = "permission denied"
REQUEST_NOT_AUTHENTICATED = "request is not authenticated"
GENERIC_RETRYABLE_PORTAL_ERRORS = (
    "something seems to have gone wrong",
    "please try again",
    "itd-exec2002",
)
LOGIN_USER_ID_SELECTOR = "#panAdhaarUserId, input[name='panAdhaarUserId']"
LOGIN_CONTINUE_BUTTON_SELECTOR = "button:has-text('Continue'), button:has-text('Buttons.Continue')"
AUTHENTICATION_RETRY_LIMIT = 3
GENERIC_PORTAL_ERROR_RETRY_LIMIT = 1
AUTHENTICATION_RETRY_DELAY_SECONDS = 1.0


class IncomeTaxLoginManager:
    def __init__(self) -> None:
        self._session: PendingIncomeTaxLogin | None = None
        self._lock = asyncio.Lock()
        self._download_lock = asyncio.Lock()

    async def start(
        self,
        credentials: IncomeTaxCredentials,
        browser_choice: str,
        use_system_edge: bool,
    ) -> tuple[str, str, str]:
        async with self._lock:
            reusable = await self._reuse_existing_session_locked(credentials.login)
            if reusable is not None:
                return reusable
            if self._session is not None:
                await self._close_locked()
            session = await launch_income_tax_browser(browser_choice, use_system_edge, credentials.login)
            self._session = session
            try:
                page = await connect_income_tax_session(session)
                state, message = await self._submit_credentials(page, credentials)
                if session.context is not None:
                    session.page = next((candidate for candidate in reversed(session.context.pages) if not candidate.is_closed()), session.page)
                if state == "logged_in":
                    await detach_income_tax_session(session)
                if state not in {"logged_in", "confirmation_required", "manual_action_required"}:
                    return session.login_id, state, message
                return session.login_id, state, message
            except IncomeTaxStageError as exc:
                logger.warning(
                    "Income Tax login failed at stage '{}': {}: {}",
                    exc.stage,
                    type(exc.__cause__).__name__ if exc.__cause__ is not None else type(exc).__name__,
                    exc.safe_detail,
                )
                if exc.browser_closed:
                    return "", "error", "Income Tax browser was closed before login completed."
                return (
                    session.login_id,
                    "manual_action_required",
                    f"Income Tax login needs manual action while {exc.stage}. The browser is open; complete login there, then retry.",
                )
            except Exception as exc:
                logger.warning(
                    "Income Tax login failed outside portal stages: {}: {}",
                    type(exc).__name__,
                    safe_exception_detail(exc),
                )
                return (
                    session.login_id if self._session is not None else "",
                    "manual_action_required",
                    "Income Tax login could not be completed automatically. The browser is open; complete login there, then retry.",
                )

    async def continue_dual_login(self, login_id: str) -> tuple[str, str]:
        async with self._lock:
            session = self._session
            if session is None or session.login_id != str(login_id or "").strip():
                return "error", "The Income Tax login request is no longer active. Please start again."
            page = await connect_income_tax_session(session)

            if await self._is_logged_in_dashboard(page, session.pan):
                await detach_income_tax_session(session)
                return "logged_in", "Income Tax portal login successful."

            button = await self._find_visible_button(page, "Login Here")
            if button is None:
                return "error", "The portal is no longer asking for dual-login confirmation."

            await human_click(page, button)
            state, message = await self._wait_for_result(page, session.pan)
            if state == "logged_in":
                await detach_income_tax_session(session)
            if state not in {"logged_in", "manual_action_required", "confirmation_required"}:
                await self._close_locked()
            return state, message

    async def close(self) -> None:
        async with self._lock:
            await self._close_locked()

    async def cancel(self, login_id: str) -> None:
        async with self._lock:
            session = self._session
            if session is not None and session.login_id == str(login_id or "").strip():
                await self._close_locked()

    async def download_basic_data(
        self,
        login_id: str,
        assessment_year: str,
        items: list[IncomeTaxBasicDataItem],
        progress_callback: Callable[[str, int], None] | None = None,
    ) -> BasicDataDownloadResult:
        if self._download_lock.locked():
            return BasicDataDownloadResult(
                state="running",
                message="Income Tax Basic Dump is already running. Wait for the current download to finish.",
            )
        async with self._download_lock:
            async with self._lock:
                session = self._session
                if session is None or session.login_id != str(login_id or "").strip():
                    return BasicDataDownloadResult(
                        state="manual_action_required",
                        message="Income Tax login session is not active. Finish login from the app, then retry.",
                    )
                try:
                    await connect_income_tax_session(session)
                    session.page = await efiling_page_for(session.page)
                    return await download_basic_data(
                        page=session.page,
                        browser_context=session.context,
                        pan=session.pan,
                        assessment_year=assessment_year,
                        items=items,
                        progress_callback=progress_callback,
                        launch_style=session.launch_style,
                        browser_name=session.browser_name,
                        headless=session.headless,
                    )
                except RuntimeError as exc:
                    return BasicDataDownloadResult(
                        state="manual_action_required",
                        message=str(exc) or "Income Tax portal needs manual action. Complete it in the browser, then retry.",
                    )
                except Exception as exc:
                    logger.warning(
                        "Income Tax basic data download needs manual action: bucket={} raw={}",
                        safe_exception_detail(exc),
                        full_exception_detail(exc),
                    )
                    return BasicDataDownloadResult(
                        state="manual_action_required",
                        message="Income Tax portal did not complete the download flow. Complete/recover the browser session, then retry.",
                    )
                finally:
                    if session.browser_process.poll() is None:
                        try:
                            await detach_income_tax_session(session)
                        except Exception as exc:
                            logger.warning("Income Tax CDP detach after Basic Dump failed: {}", safe_exception_detail(exc))

    def is_download_running(self) -> bool:
        return self._download_lock.locked()

    async def status(self, login_id: str, pan: str) -> tuple[str, bool, str, str]:
        async with self._lock:
            session = self._session
            if session is None or session.login_id != str(login_id or "").strip():
                return "", False, "browser_closed", "Income Tax browser is not open."
            if session.pan != pan:
                return "", False, "client_changed", "Income Tax login belongs to a different client."
            if self._is_browser_closed(session):
                await self._close_locked()
                return "", False, "browser_closed", "Income Tax browser was closed."
            if session.page is None:
                return session.login_id, True, "logged_in", "Income Tax browser is open."
            return session.login_id, True, "manual_action_required", "Income Tax browser is open; complete the pending portal action."

    async def _reuse_existing_session_locked(self, pan: str) -> tuple[str, str, str] | None:
        session = self._session
        if session is None:
            return None
        if session.pan != pan:
            return None
        if self._is_browser_closed(session):
            await self._close_locked()
            return None
        if session.page is None:
            return session.login_id, "logged_in", "Income Tax browser is open."
        session.page = await efiling_page_for(session.page)
        if await self._is_dual_login_prompt_visible(session.page):
            return (
                session.login_id,
                "confirmation_required",
                "Dual Login detected. This client may already be logged in elsewhere.",
            )
        if await self._is_logged_in_dashboard(session.page, session.pan):
            await detach_income_tax_session(session)
            return session.login_id, "logged_in", "Income Tax portal login is active."
        ok, message = await ensure_efiling_ready(session.page, expected_pan=session.pan)
        if ok:
            await detach_income_tax_session(session)
            return session.login_id, "logged_in", "Income Tax portal login is active."
        return session.login_id, "manual_action_required", message

    @staticmethod
    def _is_browser_closed(session: PendingIncomeTaxLogin) -> bool:
        return session.browser_process.poll() is not None

    async def _submit_credentials(
        self,
        page: Page,
        credentials: IncomeTaxCredentials,
    ) -> tuple[str, str]:
        stage = "opening the login page"
        try:
            page = await open_income_tax_login_page(page, PORTAL_URL)
            user_id = page.locator(LOGIN_USER_ID_SELECTOR).first
            startup_deadline = asyncio.get_running_loop().time() + 30
            stage = "waiting for the User ID field"
            while asyncio.get_running_loop().time() < startup_deadline:
                if await user_id.count() and await user_id.is_visible():
                    break
                body_text = (await page.locator("body").inner_text()).strip().lower()
                if PORTAL_PERMISSION_DENIED in body_text:
                    return (
                        "error",
                        "The Income Tax portal denied this configured browser session. "
                        "Switch the app browser setting to Playwright Chromium and retry.",
                    )
                await asyncio.sleep(0.5)
            else:
                return "error", "The Income Tax login page did not become ready within 30 seconds."

            stage = "submitting the User ID"
            await user_id.fill(credentials.login)

            stage = "waiting for the secure access message"
            confirmation = page.get_by_role(
                "checkbox",
                name="Please confirm your secure access message displayed above",
            )
            await continue_until_secure_access(page, page.locator(LOGIN_CONTINUE_BUTTON_SELECTOR), confirmation)
            stage = "confirming the secure access message"
            await confirmation.check()
            await select_password_login_if_prompted(page)
            stage = "submitting the password"
            await page.get_by_role("textbox", name="Password").fill(credentials.password)
            await human_click(page, page.get_by_role("button", name="Continue"))
            stage = "waiting for portal confirmation"
            return await self._wait_for_result(page, credentials.login)
        except Exception as exc:
            raise IncomeTaxStageError(stage, exc) from exc

    async def _wait_for_result(self, page: Page, pan: str = "") -> tuple[str, str]:
        deadline = asyncio.get_running_loop().time() + 45
        authentication_retry_count = 0
        generic_error_retry_count = 0
        while asyncio.get_running_loop().time() < deadline:
            if await self._is_dual_login_prompt_visible(page):
                return (
                    "confirmation_required",
                    "Dual Login detected. This client may already be logged in elsewhere.",
                )

            body_text = (await page.locator("body").inner_text()).lower()
            if REQUEST_NOT_AUTHENTICATED in body_text:
                if authentication_retry_count < AUTHENTICATION_RETRY_LIMIT:
                    authentication_retry_count += 1
                    continue_button = page.get_by_role("button", name="Continue")
                    if await continue_button.count() and await continue_button.first.is_visible():
                        await human_click(page, continue_button)
                        await asyncio.sleep(AUTHENTICATION_RETRY_DELAY_SECONDS)
                        continue
                return (
                    "manual_action_required",
                    "Income Tax portal still shows 'Request is not authenticated'. The browser is open; click Continue manually.",
                )

            if any(error_text in body_text for error_text in GENERIC_RETRYABLE_PORTAL_ERRORS):
                if generic_error_retry_count < GENERIC_PORTAL_ERROR_RETRY_LIMIT:
                    generic_error_retry_count += 1
                    continue_button = page.get_by_role("button", name="Continue")
                    if await continue_button.count() and await continue_button.first.is_visible():
                        await human_click(page, continue_button)
                        await asyncio.sleep(AUTHENTICATION_RETRY_DELAY_SECONDS)
                        continue
                return (
                    "manual_action_required",
                    "Income Tax portal still shows an error. The browser is open; click Continue manually.",
                )

            if "invalid user id or password" in body_text or "invalid username or password" in body_text:
                return "wrong_password", "The Income Tax portal rejected these credentials."

            if await recover_if_itr_file_return_page(
                page,
                reason="post-login ITR filing page",
                expected_pan=pan,
            ):
                continue

            if await self._is_logged_in_dashboard(page, pan):
                return "logged_in", "Income Tax portal login successful."
            await asyncio.sleep(0.5)

        return (
            "manual_action_required",
            "Income Tax portal did not confirm login yet. The browser is open; continue manually if needed.",
        )

    @staticmethod
    async def _find_visible_button(page: Page, label: str):
        candidates = [
            page.get_by_role("button", name=label),
            page.get_by_text(label, exact=True),
            page.locator(f"button:has-text('{label}')"),
        ]
        for candidate in candidates:
            try:
                if await candidate.count() and await candidate.first.is_visible():
                    return candidate
            except Exception:
                continue
        return None

    @staticmethod
    async def _is_dual_login_prompt_visible(page: Page) -> bool:
        candidates = [
            page.get_by_text(DUAL_LOGIN_TEXT, exact=False),
            page.get_by_role("button", name="Login Here"),
            page.locator("button:has-text('Login Here')"),
        ]
        for candidate in candidates:
            try:
                if await candidate.count() and await candidate.first.is_visible():
                    return True
            except Exception:
                continue
        return False

    @staticmethod
    async def _is_logged_in_dashboard(page: Page, pan: str) -> bool:
        try:
            body_text = (await page.locator("body").inner_text(timeout=1_000)).lower()
            clean_pan = str(pan or "").strip().lower()
            if clean_pan and clean_pan not in body_text:
                return False
        except Exception:
            return False
        menu = page.get_by_role("menuitem", name="e-File")
        responsive_menu = page.locator("mat-icon").filter(has_text="menu")
        try:
            desktop_menu_ready = await menu.count() and await menu.first.is_visible() and await menu.first.is_enabled()
            small_menu_ready = await responsive_menu.count() and await responsive_menu.first.is_visible()
            confirmed = bool(
                is_efiling_dashboard_url(page.url)
                and (desktop_menu_ready or small_menu_ready)
            )
            if confirmed:
                logger.info("Income Tax login confirmed via PAN on e-filing dashboard.")
            return confirmed
        except Exception:
            return False

    async def _close_locked(self) -> None:
        session = self._session
        self._session = None
        if session is None:
            return
        await close_pending_income_tax_session(session)


income_tax_login_manager = IncomeTaxLoginManager()
