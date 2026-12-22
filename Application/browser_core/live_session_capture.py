from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from playwright.async_api import Page


@asynccontextmanager
async def borrow_live_portal_page(session) -> AsyncIterator[Page]:
    """Yield a temporary page in an app-owned authenticated browser context.

    Cookies and web storage never leave the Playwright context. The helper is
    browser-channel agnostic and works for app-launched Playwright Chromium,
    Chrome, and Edge sessions. Only the temporary page is closed.
    """
    source_page = getattr(session, "page", None)
    if source_page is None or source_page.is_closed():
        raise RuntimeError("The GST portal browser is not running.")
    if await session.check_login_status():
        raise RuntimeError("The GST portal session is not logged in.")

    context = source_page.context
    page = await context.new_page()
    try:
        yield page
    finally:
        if not page.is_closed():
            await page.close()
