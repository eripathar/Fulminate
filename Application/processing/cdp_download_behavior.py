from __future__ import annotations

from pathlib import Path

from playwright.async_api import Page


async def _context_id(page: Page) -> str:
    cdp = await page.context.new_cdp_session(page)
    try:
        info = await cdp.send("Target.getTargetInfo")
        return str((info.get("targetInfo") or {}).get("browserContextId") or "")
    finally:
        await cdp.detach()


async def apply_cdp_download_behavior(page: Page, target: Path) -> None:
    if not page:
        return
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    context_id = await _context_id(page)
    if not context_id:
        raise RuntimeError("Could not identify the browser context for GST download routing.")
    cdp = await page.context.new_cdp_session(page)
    try:
        await cdp.send(
            "Browser.setDownloadBehavior",
            {"behavior": "allow", "downloadPath": str(target), "browserContextId": context_id},
        )
    finally:
        await cdp.detach()


async def apply_default_download_behavior(page: Page) -> None:
    if not page:
        return
    context_id = await _context_id(page)
    if not context_id:
        raise RuntimeError("Could not identify the browser context for GST download routing.")
    cdp = await page.context.new_cdp_session(page)
    try:
        await cdp.send("Browser.setDownloadBehavior", {"behavior": "default", "browserContextId": context_id})
    finally:
        await cdp.detach()
