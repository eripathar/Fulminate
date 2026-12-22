from __future__ import annotations

import re

from loguru import logger
from playwright.async_api import Page

from Incometax.human_click import human_click


async def select_password_login_if_prompted(page: Page) -> None:
    password_radio = page.get_by_role("radio", name=re.compile(r"^Password$", re.IGNORECASE))
    if not await password_radio.count():
        password_radio = page.locator("label, mat-radio-button, div").filter(has_text=re.compile(r"^Password$", re.IGNORECASE))
    target = password_radio.first
    if not await target.count() or not await target.is_visible():
        return

    logger.info("Income Tax login: selecting Password login method")
    await human_click(page, target)
    await page.get_by_role("textbox", name="Password").wait_for(state="visible", timeout=10_000)
