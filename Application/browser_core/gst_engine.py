"""Private GST browser-engine switch.

Change only this constant, then restart the sidecar before opening a new GST
session.  This is intentionally not exposed through Settings or the UI.
"""

GST_SESSION_ENGINE = "CDP"  # Set to "cdp" for GST CDP sessions.


def gst_uses_cdp() -> bool:
    return str(GST_SESSION_ENGINE or "").strip().lower() == "cdp"


def gst_session_class():
    if gst_uses_cdp():
        from Application.browser_core.cdp_session import CdpBrowserSession

        return CdpBrowserSession
    from Application.browser_core.session import BrowserSession

    return BrowserSession


def launch_sync_gst_browser(playwright, *, browser_choice: str, headless: bool, args: list[str]):
    """Launch one non-session GST automation browser using the selected engine."""
    if gst_uses_cdp():
        from Application.browser_core.cdp_runtime import launch_sync_cdp_browser

        return launch_sync_cdp_browser(
            playwright, browser_choice=browser_choice, headless=headless, args=args
        )
    channel = {"edge": "msedge", "chrome": "chrome"}.get(str(browser_choice or "").strip().lower())
    kwargs: dict[str, object] = {"headless": headless}
    if channel:
        kwargs["channel"] = channel
    if args:
        kwargs["args"] = args
    return playwright.chromium.launch(**kwargs)


async def launch_async_gst_browser(*, browser_choice: str, headless: bool, args: list[str]):
    """Return (playwright, browser, close) for non-session GST automation."""
    from playwright.async_api import async_playwright

    playwright = await async_playwright().start()
    if gst_uses_cdp():
        from Application.browser_core.cdp_runtime import launch_async_cdp_browser

        handle = await launch_async_cdp_browser(
            playwright,
            browser_choice=browser_choice,
            headless=headless,
            args=args,
            owns_playwright=True,
        )

        async def close() -> None:
            await handle.close()

        return playwright, handle.browser, close
    channel = {"edge": "msedge", "chrome": "chrome"}.get(str(browser_choice or "").strip().lower())
    kwargs: dict[str, object] = {"headless": headless}
    if channel:
        kwargs["channel"] = channel
    if args:
        kwargs["args"] = args
    browser = await playwright.chromium.launch(**kwargs)

    async def close() -> None:
        try:
            await browser.close()
        finally:
            await playwright.stop()

    return playwright, browser, close
