from __future__ import annotations

import asyncio
import re

from loguru import logger
from playwright.async_api import Page

EFILING_HOST = "eportal.incometax.gov.in"
EFILING_DASHBOARD_FRAGMENT = "/dashboard"
ITR_FILE_RETURN_FRAGMENT = "/dashboard/fileincometaxreturn"
ITR_RECOVERY_WAIT_MS = 15_000


def is_efiling_dashboard_url(url: str) -> bool:
    normalized = str(url or "").lower().split("?", 1)[0].rstrip("/")
    if EFILING_HOST not in normalized or "#" not in normalized:
        return False
    return normalized.split("#", 1)[1].rstrip("/") == EFILING_DASHBOARD_FRAGMENT


async def is_itr_file_return_page(page: Page | None) -> bool:
    if page is None or _page_is_closed(page):
        return False
    url = str(getattr(page, "url", "") or "").lower()
    if EFILING_HOST in url and ITR_FILE_RETURN_FRAGMENT in url:
        return True
    try:
        heading = page.get_by_role("heading", name=re.compile(r"Income\s+Tax\s+Return\s+\(ITR\)", re.IGNORECASE))
        return bool(await heading.count() and await heading.first.is_visible(timeout=1_000))
    except Exception:
        return False


async def recover_via_dashboard_button(
    page: Page | None,
    *,
    reason: str,
    expected_pan: str = "",
) -> bool:
    if page is None or _page_is_closed(page) or EFILING_HOST not in str(page.url or ""):
        return False

    logger.warning("Income Tax recovery: clicking Dashboard button after {}", reason)
    await page.bring_to_front()
    dashboard = await _visible_dashboard_button(page)
    if dashboard is None:
        logger.warning("Income Tax recovery: Dashboard button was not visible at {}", page.url)
        return False

    try:
        await dashboard.click(timeout=5_000, no_wait_after=True)
    except Exception:
        await dashboard.evaluate("element => element.click()")

    deadline = asyncio.get_running_loop().time() + ITR_RECOVERY_WAIT_MS / 1000
    while asyncio.get_running_loop().time() < deadline:
        if is_efiling_dashboard_url(str(page.url or "")):
            if not expected_pan or await _page_contains_pan(page, expected_pan):
                logger.info("Income Tax recovery: Dashboard click restored e-filing dashboard")
                return True
        await asyncio.sleep(0.25)

    logger.warning("Income Tax recovery: Dashboard click did not reach the verified dashboard from {}", page.url)
    return False


async def recover_if_itr_file_return_page(
    page: Page | None,
    *,
    reason: str,
    expected_pan: str = "",
) -> bool:
    if not await is_itr_file_return_page(page):
        return False
    return await recover_via_dashboard_button(page, reason=reason, expected_pan=expected_pan)


async def _visible_dashboard_button(page: Page):
    candidates = [
        page.get_by_role("menuitem", name=re.compile(r"^Dashboard$", re.IGNORECASE)),
        page.get_by_role("link", name=re.compile(r"^Dashboard$", re.IGNORECASE)),
        page.locator("a, button, [role='menuitem']").filter(has_text=re.compile(r"^Dashboard$", re.IGNORECASE)),
        page.get_by_text(re.compile(r"^Dashboard$", re.IGNORECASE)),
    ]
    for locator in candidates:
        try:
            count = await locator.count()
            for index in range(count):
                target = locator.nth(index)
                if await target.is_visible() and await target.is_enabled():
                    return target
        except Exception:
            continue
    return None


async def _page_contains_pan(page: Page, expected_pan: str) -> bool:
    clean_pan = str(expected_pan or "").strip().lower()
    if not clean_pan:
        return True
    try:
        body_text = (await page.locator("body").inner_text(timeout=2_000)).lower()
    except Exception:
        return False
    return clean_pan in body_text


def _page_is_closed(page: Page) -> bool:
    try:
        return bool(page.is_closed())
    except Exception:
        return False
