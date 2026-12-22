from __future__ import annotations

import asyncio
import re

from loguru import logger
from playwright.async_api import Page

from Incometax.human_click import cdp_clear_hover, cdp_click, cdp_hover
from Incometax.portal_helpers import (
    bounded_navigation_backoff,
    click_when_ready,
    log_navigation_state,
    wait_for_portal_idle,
    wait_for_visible,
)

MENU_RESET_WAIT_MS = 2_500
MENU_RETRY_ATTEMPTS = 2
SECOND_MENU_INDEX = 1
INCOME_TAX_RETURNS_TARGET_RE = re.compile(
    r"Download\s+Pre-?Filled\s+Data|View\s+Annual\s+Information\s+Statement|View\s+Form\s+26AS",
    re.IGNORECASE,
)
RESPONSIVE_DRAWER_SELECTOR = "mat-drawer .mat-drawer-inner-container"
RESPONSIVE_MENU_WAIT_MS = 7_000


async def open_efile_income_tax_returns_menu(page: Page) -> None:
    last_error: Exception | None = None
    for attempt in range(1, MENU_RETRY_ATTEMPTS + 1):
        await log_navigation_state(
            page,
            step="open_income_tax_returns_menu",
            attempt=attempt,
            expected="e-File > Income Tax Returns",
        )
        try:
            await _reset_income_tax_menu_state(page)
            await wait_for_portal_idle(page, description="e-File menu", timeout_ms=180_000)
            if await _desktop_efile_menu_visible(page):
                await _open_desktop_income_tax_returns_menu(page)
            else:
                await _open_responsive_income_tax_returns_menu(page)
            logger.info("Income Tax: opened e-File > Income Tax Returns menu")
            return
        except Exception as exc:
            last_error = exc
            await log_navigation_state(
                page,
                step="open_income_tax_returns_menu",
                attempt=attempt,
                expected="e-File > Income Tax Returns",
                reason=str(exc) or type(exc).__name__,
                level="warning",
            )
            if attempt < MENU_RETRY_ATTEMPTS:
                await bounded_navigation_backoff(page, attempt, reason="menu open retry")
    raise RuntimeError("Income Tax portal could not open e-File > Income Tax Returns menu.") from last_error


async def click_income_tax_returns_submenu_item(page: Page, name: str | re.Pattern[str], description: str) -> None:
    await open_efile_income_tax_returns_menu(page)
    target = income_tax_returns_submenu_item(page, name)
    visible_target = await _wait_for_any_visible(target, description, timeout_ms=7_000)
    try:
        await visible_target.click(timeout=5_000, no_wait_after=True)
    except Exception as exc:
        logger.debug("Income Tax portal visible menu click fallback for {}: {}", description, exc)
        await visible_target.evaluate("element => element.click()")
    logger.info("Income Tax portal menu click: {}", description)


def income_tax_returns_submenu_item(page: Page, name: str | re.Pattern[str]):
    return page.locator("a.mat-mdc-list-item, [role='menuitem']").filter(has_text=name)


async def _desktop_efile_menu_visible(page: Page) -> bool:
    menu = _desktop_efile_menu(page)
    try:
        await _wait_for_any_visible(menu, "desktop e-File menu", timeout_ms=2_500)
        return True
    except Exception:
        return False


def _desktop_efile_menu(page: Page):
    return page.locator(
        "xpath=//*[self::a or self::button or @role='menuitem']"
        "[contains(concat(' ', normalize-space(.), ' '), ' e-File ')]"
    )


async def responsive_efiling_ready(page: Page, expected_pan: str = "") -> bool:
    try:
        if "/dashboard" not in page.url:
            return False
        if expected_pan:
            body = await page.locator("body").inner_text(timeout=2_000)
            if expected_pan.upper() not in body.upper():
                return False
        hamburger = _responsive_menu_button(page)
        return bool(await hamburger.count() and await hamburger.is_visible())
    except Exception:
        return False


async def _open_desktop_income_tax_returns_menu(page: Page) -> None:
    efile_menu = await _wait_for_any_visible(_desktop_efile_menu(page), "e-File menu", timeout_ms=7_000)
    await click_when_ready(
        page,
        efile_menu,
        "e-File menu",
        timeout_ms=15_000,
    )
    returns_menu = page.locator(
        "xpath=//*[self::a or self::button or @role='menuitem']"
        "[contains(normalize-space(.), 'Income Tax Returns')]"
    )
    returns_menu = await _wait_for_any_visible(returns_menu, "Income Tax Returns menu", timeout_ms=7_000)
    await wait_for_portal_idle(page, description="Income Tax Returns menu hover", timeout_ms=180_000)
    await cdp_hover(page, returns_menu)
    await _wait_for_any_visible(income_tax_returns_submenu_item(page, INCOME_TAX_RETURNS_TARGET_RE), "Income Tax Returns submenu", timeout_ms=7_000)


async def _open_responsive_income_tax_returns_menu(page: Page) -> None:
    target = income_tax_returns_submenu_item(page, INCOME_TAX_RETURNS_TARGET_RE)
    if await _visible_count(target):
        return

    drawer = page.locator(RESPONSIVE_DRAWER_SELECTOR)
    if not await _visible_count(drawer):
        hamburger = _responsive_menu_button(page)
        await wait_for_visible(hamburger, "responsive navigation menu", timeout_ms=RESPONSIVE_MENU_WAIT_MS)
        try:
            await hamburger.click(timeout=3_000, no_wait_after=True)
        except Exception as exc:
            logger.debug("Income Tax responsive navigation normal click fallback: {}", exc)
            await hamburger.evaluate("element => element.click()")
        await wait_for_visible(drawer, "responsive navigation drawer", timeout_ms=RESPONSIVE_MENU_WAIT_MS)

    if not await _visible_count(_responsive_item(page, re.compile(r"^e-File\b", re.IGNORECASE))):
        raise RuntimeError("Income Tax responsive drawer opened without e-File menu.")

    efile_item = _responsive_item(page, re.compile(r"^e-File\b", re.IGNORECASE))
    returns_item = _responsive_item(page, re.compile(r"^Income\s+Tax\s+Returns\b", re.IGNORECASE))
    if not await _visible_count(returns_item):
        await cdp_click(page, efile_item)
        await wait_for_visible(returns_item, "responsive Income Tax Returns menu", timeout_ms=RESPONSIVE_MENU_WAIT_MS)

    if not await _visible_count(target):
        await cdp_click(page, returns_item)
        await _wait_for_any_visible(target, "responsive Income Tax Returns submenu", timeout_ms=RESPONSIVE_MENU_WAIT_MS)


def _responsive_item(page: Page, name: str | re.Pattern[str]):
    return page.locator(f"{RESPONSIVE_DRAWER_SELECTOR} a.mat-mdc-list-item").filter(has_text=name)


def _responsive_menu_button(page: Page):
    return page.locator("button:has(mat-icon:has-text('menu')), mat-icon:has-text('menu')").first


async def _visible_count(locator) -> int:
    try:
        count = await locator.count()
        visible = 0
        for index in range(count):
            if await locator.nth(index).is_visible():
                visible += 1
        return visible
    except Exception:
        return 0


async def _wait_for_any_visible(locator, description: str, *, timeout_ms: int):
    deadline = asyncio.get_running_loop().time() + (timeout_ms / 1000)
    while asyncio.get_running_loop().time() < deadline:
        try:
            count = await locator.count()
            for index in range(count):
                item = locator.nth(index)
                if await item.is_visible():
                    return item
        except Exception:
            pass
        await asyncio.sleep(0.2)
    raise RuntimeError(f"Income Tax portal did not show {description} within {timeout_ms // 1000} seconds.")


async def _reset_income_tax_menu_state(page: Page) -> None:
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    try:
        await cdp_clear_hover(page)
    except Exception:
        pass
    stale_menu_text = page.locator(
        "xpath=//*[contains(normalize-space(.), 'View Bulk Filed Forms Status') "
        "or contains(normalize-space(.), 'File Income Tax Forms')]"
    )
    try:
        await stale_menu_text.first.wait_for(state="hidden", timeout=MENU_RESET_WAIT_MS)
    except Exception:
        logger.debug("Income Tax menu reset: stale flyout text did not fully disappear before retry")
