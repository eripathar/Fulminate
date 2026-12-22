from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException

from Application.modules.registry import get_module_registry
from Application.browser_core.gst_engine import launch_async_gst_browser
from Application.sidecar.search_tp_sidecar import SearchTpOpenPublicRequest
router = APIRouter()
# TODO(Security #6): Bound retained public-search browsers and clean up
# replaced, failed, idle and shutdown sessions.
_OPEN_PUBLIC_BROWSERS: dict[str, Any] = {}


@router.post("/captcha/preload")
async def preload_search_tp_captcha() -> dict[str, str]:
    module = get_module_registry().load_interaction("captcha-interaction")
    if module is None:
        return {"status": "unavailable"}
    try:
        status = module.preload()
        if status != "unavailable":
            asyncio.create_task(asyncio.to_thread(module.warm), name="captcha-worker-search-tp-warmup")
        return {"status": status}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=f"CAPTCHA preparation is unavailable: {exc}") from exc


@router.post("/open-public")
async def open_public_search_tp(req: SearchTpOpenPublicRequest) -> dict[str, str]:
    from Application.utilities.search_tp.models import GSTIN_SEARCH_URL

    gstin = str(req.gstin or "").strip().upper()
    if not gstin:
        raise HTTPException(status_code=400, detail="GSTIN is required.")
    module = get_module_registry().load_interaction("captcha-interaction")
    interaction = module.create_search_interaction() if module else None
    try:
        headless = bool(req.headless) if interaction is not None and interaction.automatic else False
        playwright, browser, close_browser = await launch_async_gst_browser(
            browser_choice=req.browser_choice,
            headless=headless,
            args=[] if headless else ["--start-maximized"],
        )
        context = await browser.new_context(no_viewport=not headless)
        page = await context.new_page()
        _OPEN_PUBLIC_BROWSERS[gstin] = {"playwright": playwright, "browser": browser, "context": context, "page": page, "close": close_browser}
        await page.goto(GSTIN_SEARCH_URL, wait_until="domcontentloaded", timeout=60_000)
        gstin_box = page.locator("#for_gstin").first
        await gstin_box.wait_for(state="visible", timeout=30_000)
        await gstin_box.click()
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")
        await page.keyboard.type(gstin, delay=10)
        await _trigger_public_search_tp_captcha(page, gstin_box, gstin)
        if interaction is None or not interaction.automatic:
            captcha_input = page.locator("#fo-captcha, input[name='cap'], input[id*='captcha' i], input[name*='captcha' i]").first
            await captcha_input.click(timeout=10_000)
            return {"message": "Taxpayer search opened.", "gstin": gstin}
        await interaction.run_public(page, gstin)
        return {"message": "Taxpayer search complete.", "gstin": gstin}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def _trigger_public_search_tp_captcha(page: Any, gstin_box: Any, gstin: str) -> None:
    captcha_input = page.locator("#fo-captcha, input[name='cap'], input[id*='captcha' i], input[name*='captcha' i]").first
    try:
        if await captcha_input.count() and await captcha_input.is_visible():
            await captcha_input.click()
            await page.keyboard.type("A")
            await page.keyboard.press("Backspace")
            await page.wait_for_timeout(100)
    except Exception:
        pass
    captcha_image = page.locator("#imgCaptcha, img[id*='captcha' i], img[src*='captcha' i]").first
    try:
        if await captcha_image.count() and await captcha_image.is_visible():
            return
    except Exception:
        pass
    await gstin_box.click()
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    await page.wait_for_timeout(50)
    await page.keyboard.type(gstin, delay=10)
    await page.wait_for_timeout(100)
