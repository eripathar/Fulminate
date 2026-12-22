from __future__ import annotations

import asyncio

from playwright.async_api import Page

CDP_HOVER_SETTLE_MS = 80


async def human_click(page: Page, locator) -> None:
    target = locator.first
    try:
        await target.scroll_into_view_if_needed(timeout=3_000)
    except Exception:
        pass
    try:
        box = await target.bounding_box()
    except Exception:
        box = None
    if not box:
        await target.click()
        return

    x = float(box["x"]) + float(box["width"]) * 0.52
    y = float(box["y"]) + float(box["height"]) * 0.55
    await page.mouse.move(x - 6, y - 4, steps=8)
    await asyncio.sleep(0.05)
    await page.mouse.move(x, y, steps=5)
    await asyncio.sleep(0.08)
    await page.mouse.down()
    await asyncio.sleep(0.11)
    await page.mouse.up()


async def cdp_hover(page: Page, locator, *, dom_followup: bool = True) -> None:
    target = locator.first
    point = await _target_point(target)
    if point is None:
        await target.hover(timeout=3_000)
        return

    x, y = point
    session = await page.context.new_cdp_session(page)
    try:
        await session.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": max(1, x - 8), "y": max(1, y - 5)})
        await session.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        await asyncio.sleep(CDP_HOVER_SETTLE_MS / 1000)
        if dom_followup:
            await _dispatch_dom_hover_followup(target)
    finally:
        await session.detach()


async def cdp_click(page: Page, locator) -> None:
    target = locator.first
    point = await _target_point(target)
    if point is None:
        await target.click(timeout=3_000)
        return

    x, y = point
    session = await page.context.new_cdp_session(page)
    try:
        await session.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        await asyncio.sleep(0.05)
        await session.send(
            "Input.dispatchMouseEvent",
            {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
        )
        await asyncio.sleep(0.07)
        await session.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
        )
    finally:
        await session.detach()


async def cdp_clear_hover(page: Page) -> None:
    session = await page.context.new_cdp_session(page)
    try:
        await session.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 1, "y": 1})
    finally:
        await session.detach()


async def _target_point(locator) -> tuple[float, float] | None:
    target = locator.first
    try:
        await target.scroll_into_view_if_needed(timeout=3_000)
    except Exception:
        pass
    try:
        box = await target.bounding_box()
    except Exception:
        box = None
    if not box:
        return None
    return (
        float(box["x"]) + float(box["width"]) * 0.52,
        float(box["y"]) + float(box["height"]) * 0.55,
    )


async def _dispatch_dom_hover_followup(locator) -> None:
    try:
        await locator.first.evaluate(
            """element => {
                const rect = element.getBoundingClientRect();
                const init = {
                    bubbles: true,
                    cancelable: true,
                    view: window,
                    clientX: rect.left + rect.width * 0.52,
                    clientY: rect.top + rect.height * 0.55,
                };
                element.dispatchEvent(new MouseEvent("mouseover", init));
                element.dispatchEvent(new MouseEvent("mouseenter", {...init, bubbles: false}));
                element.dispatchEvent(new MouseEvent("mousemove", init));
            }"""
        )
    except Exception:
        pass
