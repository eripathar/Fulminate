from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from Incometax.browser_session import PendingIncomeTaxLogin

LOGOUT_ATTEMPT_TIMEOUT_SECONDS = 25
LOGOUT_VERIFY_TIMEOUT_MS = 15_000
LOGOUT_MENU_WAIT_MS = 3_000
LOGOUT_TEXT_RE = re.compile(r"^Log\s*Out$", re.IGNORECASE)
LOGGED_OUT_TEXT_RE = re.compile(
    r"You\s+have\s+been\s+Logged\s*out\s+Successfully|Logged\s*out\s+Successfully",
    re.IGNORECASE,
)


async def close_pending_income_tax_session(session: "PendingIncomeTaxLogin") -> None:
    await _logout_before_close(session)
    try:
        if session.context is not None:
            await session.context.close()
    except Exception:
        pass
    try:
        if session.browser is not None:
            await session.browser.close()
    except Exception:
        pass
    try:
        if session.playwright is not None:
            await session.playwright.stop()
    except Exception:
        pass
    try:
        if session.browser_process.poll() is None:
            session.browser_process.terminate()
            await asyncio.wait_for(asyncio.to_thread(session.browser_process.wait), timeout=5)
    except Exception:
        try:
            session.browser_process.kill()
        except Exception:
            pass
    try:
        session.profile_dir.cleanup()
    except Exception:
        pass


async def _logout_before_close(session: "PendingIncomeTaxLogin") -> None:
    try:
        await asyncio.wait_for(_logout_income_tax_portal(session), timeout=LOGOUT_ATTEMPT_TIMEOUT_SECONDS)
    except Exception as exc:
        logger.warning("Income Tax logout before browser close was not confirmed: {}: {}", type(exc).__name__, exc)


async def _logout_income_tax_portal(session: "PendingIncomeTaxLogin") -> None:
    from Incometax.browser_session import connect_income_tax_session
    from Incometax.human_click import cdp_click
    from Incometax.portal_helpers import EFILING_HOST, _safe_page_url, efiling_page_for

    await connect_income_tax_session(session)
    page = await efiling_page_for(session.page)
    if page.is_closed() or EFILING_HOST not in str(page.url or ""):
        return
    confirmation = await _logged_out_confirmation(page)
    if confirmation:
        logger.info("Income Tax logout already confirmed before close: {}", confirmation)
        return

    await _open_account_menu(page)
    logout_item = await _visible_logout_item(page)
    if logout_item is None:
        raise RuntimeError("Income Tax Log Out menu item was not visible")
    try:
        await logout_item.click(timeout=LOGOUT_MENU_WAIT_MS, no_wait_after=True)
    except Exception:
        await cdp_click(page, logout_item)
    confirmation = await _wait_for_logged_out(page)
    if not confirmation:
        raise RuntimeError("logout confirmation not visible")
    logger.info("Income Tax logout confirmed before close: {} url={}", confirmation, _safe_page_url(page))


async def _open_account_menu(page) -> None:
    from Incometax.human_click import cdp_click

    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass

    candidates = [
        page.locator("button.profileMenubtn[aria-haspopup='menu']"),
        page.locator("button.mat-mdc-menu-trigger.profileMenubtn"),
        page.get_by_role("button", name=re.compile(r"Individual", re.IGNORECASE)),
        page.get_by_text("Individual", exact=True),
        page.locator(
            "xpath=//*[normalize-space()='Individual']/ancestor::*"
            "[self::button or @role='button' or contains(@class,'dropdown') or contains(@class,'profile')][1]"
        ),
        page.locator(
            "xpath=//*[contains(@class,'profile') or contains(@class,'account') or contains(@class,'user')]"
            "[.//*[normalize-space()='Individual'] or contains(normalize-space(.),'Individual')]"
        ),
    ]
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            if not await candidate.count():
                continue
            try:
                await candidate.first.click(timeout=LOGOUT_MENU_WAIT_MS)
            except Exception:
                await cdp_click(page, candidate)
            if await _is_logout_item_visible(page):
                return
        except Exception as exc:
            last_error = exc
    raise RuntimeError("could not open Income Tax account menu") from last_error


async def _is_logout_item_visible(page) -> bool:
    return await _visible_logout_item(page) is not None


async def _visible_logout_item(page):
    locators = [
        page.get_by_role("menuitem", name=LOGOUT_TEXT_RE),
        page.get_by_text(LOGOUT_TEXT_RE),
    ]
    for locator in locators:
        try:
            count = await locator.count()
            for index in range(count):
                item = locator.nth(index)
                if await item.is_visible():
                    return item
        except Exception:
            continue
    return None


async def _wait_for_logged_out(page) -> str:
    deadline = asyncio.get_running_loop().time() + (LOGOUT_VERIFY_TIMEOUT_MS / 1000)
    while asyncio.get_running_loop().time() < deadline:
        if page.is_closed():
            return "page-closed-after-logout"
        confirmation = await _logged_out_confirmation(page)
        if confirmation:
            return confirmation
        await _click_logout_confirmation_if_present(page)
        await page.wait_for_timeout(500)
    return ""


async def _click_logout_confirmation_if_present(page) -> None:
    candidates = [
        page.get_by_role("button", name=re.compile(r"^(Yes|OK|Confirm|Log\s*Out)$", re.IGNORECASE)),
        page.locator("button").filter(has_text=re.compile(r"^(Yes|OK|Confirm|Log\s*Out)$", re.IGNORECASE)),
    ]
    for candidate in candidates:
        try:
            if await candidate.count() and await candidate.first.is_visible():
                await candidate.first.click(timeout=1_500, force=True, no_wait_after=True)
                return
        except Exception:
            if page.is_closed() or await _logged_out_confirmation(page):
                return
            continue


async def _logged_out_confirmation(page) -> str:
    url = str(page.url or "").lower()
    if "/feedback/logout" in url:
        return "logout-feedback-url"
    if "/login" in url:
        return "login-url"
    try:
        logged_out_text = page.get_by_text(LOGGED_OUT_TEXT_RE)
        if await logged_out_text.count() and await logged_out_text.first.is_visible():
            return "logged-out-text"
    except Exception:
        pass
    try:
        user_id = page.get_by_role("textbox", name=re.compile(r"Enter\s+your\s+User\s+ID", re.IGNORECASE))
        if await user_id.count() and await user_id.first.is_visible():
            return "login-form"
    except Exception:
        pass
    try:
        login_text = page.get_by_text(re.compile(r"Login\s+to\s+e-?Filing|Login", re.IGNORECASE))
        dashboard_menu = page.get_by_role("menuitem", name="e-File")
        if await login_text.count() and not (await dashboard_menu.count() and await dashboard_menu.first.is_visible()):
            return "login-text"
    except Exception:
        pass
    return ""
