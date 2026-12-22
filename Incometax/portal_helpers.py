from __future__ import annotations

from Application.storage_paths import logs_root

import asyncio
import os
import random
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from loguru import logger
from playwright.async_api import BrowserContext, Page, TimeoutError as PlaywrightTimeoutError

from Incometax.human_click import human_click

EFILING_DASHBOARD_FRAGMENT = "/dashboard"
EFILING_LOGIN_FRAGMENT = "/login"
EFILING_HOST = "eportal.incometax.gov.in"
TRACES_HOST = "tdscpc.gov.in"
AIS_HOST = "ais.insight.gov.in"
PORTAL_SELECTOR_WAIT_MS = 30_000
PORTAL_CLICK_RETRY_INTERVAL_MS = 500
PORTAL_IDLE_WAIT_MS = 180_000
PORTAL_BUSY_CHECK_INTERVAL_MS = 500
PORTAL_BUSY_OVERLAY_SELECTOR = (
    ".customLoaderBackdrop.cdk-overlay-backdrop-showing, "
    ".cdk-overlay-backdrop-showing.customLoaderBackdrop, "
    ".cdk-overlay-backdrop-showing:has-text('Loading'), "
    "mat-spinner, .mat-mdc-progress-spinner, [role='progressbar']"
)
MENU_FIRST_BACKOFF_MS = (700, 1_200)
MENU_SECOND_BACKOFF_MS = (1_400, 2_200)
INCOME_TAX_DEBUG_SCREENSHOTS_ENV = "INCOME_TAX_DEBUG_SCREENSHOTS"
LOGIN_NAVIGATION_ATTEMPTS = 3
LOGIN_NAVIGATION_TIMEOUT_MS = 60_000
LOGIN_NAVIGATION_SETTLE_MS = 10_000
LOGIN_PAGE_NETWORKIDLE_MS = 8_000
LOGIN_PAGE_READY_MS = 25_000
USER_ID_CONTINUE_ATTEMPTS = 3
SECURE_ACCESS_WAIT_MS = 12_000
INCOME_TAX_LOGIN_URL_FRAGMENT = "/login"
INCOME_TAX_PERMISSION_DENIED = "permission denied"
LOGIN_USER_ID_SELECTOR = "#panAdhaarUserId, input[name='panAdhaarUserId']"


async def open_income_tax_login_page(page: Page, login_url: str) -> Page:
    """Open the Income Tax login page with GST-style retry logging."""
    target_page = page
    last_reason = ""
    for attempt in range(1, LOGIN_NAVIGATION_ATTEMPTS + 1):
        try:
            logger.info(
                "Income Tax login navigation attempt {}/{} from {}",
                attempt,
                LOGIN_NAVIGATION_ATTEMPTS,
                _safe_page_url(target_page),
            )
            await target_page.goto(
                login_url,
                wait_until="commit",
                timeout=LOGIN_NAVIGATION_TIMEOUT_MS,
            )
            await _settle_income_tax_page(target_page)
            reason = await _income_tax_login_page_failure_reason(target_page)
            if not reason:
                logger.info("Income Tax login page opened at {}", _safe_page_url(target_page))
                return target_page
            last_reason = reason
        except Exception as exc:
            last_reason = _navigation_exception_hint(exc)

        current_url = _safe_page_url(target_page)
        logger.warning(
            "Income Tax login navigation failed on attempt {}/{}: {} @ {}",
            attempt,
            LOGIN_NAVIGATION_ATTEMPTS,
            last_reason,
            current_url,
        )
        if attempt >= LOGIN_NAVIGATION_ATTEMPTS:
            break
        if current_url == "about:blank" and attempt == 1:
            target_page = await _fresh_page_after_blank_start(target_page)
        await target_page.wait_for_timeout(750 * attempt)

    raise RuntimeError(
        f"Income Tax login page did not open after {LOGIN_NAVIGATION_ATTEMPTS} attempts: "
        f"{last_reason or 'unknown navigation failure'}"
    )


async def continue_until_secure_access(page: Page, continue_button, confirmation_checkbox) -> None:
    last_error: Exception | None = None
    for attempt in range(1, USER_ID_CONTINUE_ATTEMPTS + 1):
        try:
            logger.info("Income Tax login: clicking User ID Continue ({}/{})", attempt, USER_ID_CONTINUE_ATTEMPTS)
            await click_when_ready(
                page,
                continue_button,
                "Income Tax User ID Continue button",
                timeout_ms=5_000,
                flaky=True,
            )
            await confirmation_checkbox.wait_for(state="visible", timeout=SECURE_ACCESS_WAIT_MS)
            return
        except PlaywrightTimeoutError as exc:
            last_error = exc
            logger.warning(
                "Income Tax login: secure access message not visible after Continue ({}/{})",
                attempt,
                USER_ID_CONTINUE_ATTEMPTS,
            )
        except Exception as exc:
            last_error = exc
            logger.warning(
                "Income Tax login: User ID Continue failed ({}/{}): {}",
                attempt,
                USER_ID_CONTINUE_ATTEMPTS,
                _navigation_exception_hint(exc),
            )
        if attempt < USER_ID_CONTINUE_ATTEMPTS:
            await page.wait_for_timeout(1_000 * attempt)
    raise RuntimeError(
        "Income Tax portal did not show the secure access message after Continue. "
        "The browser is open for manual login."
    ) from last_error


async def _settle_income_tax_page(page: Page) -> None:
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=LOGIN_NAVIGATION_SETTLE_MS)
    except Exception as exc:
        logger.debug("Income Tax login domcontentloaded settle fallback: {}", _navigation_exception_hint(exc))
    try:
        await page.wait_for_load_state("networkidle", timeout=LOGIN_PAGE_NETWORKIDLE_MS)
    except Exception as exc:
        logger.debug("Income Tax login networkidle settle fallback: {}", _navigation_exception_hint(exc))


async def _income_tax_login_page_failure_reason(page: Page) -> str:
    if page.is_closed():
        return "browser page closed during login navigation"
    current_url = _safe_page_url(page)
    try:
        user_id = page.locator(LOGIN_USER_ID_SELECTOR).first
        await user_id.wait_for(state="visible", timeout=LOGIN_PAGE_READY_MS)
        return ""
    except Exception:
        pass
    try:
        user_id = page.get_by_role("textbox", name="Enter your User ID")
        await user_id.first.wait_for(state="visible", timeout=1_500)
        return ""
    except Exception:
        pass
    body_text = ""
    try:
        body_text = (await page.locator("body").inner_text(timeout=1_500)).strip().lower()
    except Exception:
        body_text = ""
    if INCOME_TAX_PERMISSION_DENIED in body_text:
        return "portal permission denied page"
    if current_url == "about:blank":
        return "navigation left browser on about:blank"
    if INCOME_TAX_LOGIN_URL_FRAGMENT not in current_url.lower():
        return f"portal landed on unexpected URL {current_url}"
    return "login page loaded but User ID field was not visible"


async def _fresh_page_after_blank_start(page: Page) -> Page:
    logger.info("Income Tax login navigation recovery: opening a fresh tab after about:blank")
    fresh_page = await page.context.new_page()
    try:
        await page.close()
    except Exception:
        pass
    return fresh_page


def _navigation_exception_hint(exc: BaseException) -> str:
    text = str(exc or "").strip()
    lowered = text.lower()
    for marker in ("net::err_", "timeout", "target page, context or browser has been closed"):
        index = lowered.find(marker)
        if index >= 0:
            end = min(len(text), index + 120)
            return text[index:end].replace("\n", " ")
    return f"{type(exc).__name__}: Playwright portal navigation failed"


def _safe_page_url(page: Page) -> str:
    try:
        return _redact_url_for_log(str(page.url or "about:blank"))
    except Exception:
        return "unknown"


def _redact_url_for_log(url: str) -> str:
    if not url or url == "about:blank":
        return url or "about:blank"
    try:
        parts = urlsplit(url)
    except Exception:
        return "redacted-url"
    fragment = parts.fragment
    if "?" in fragment:
        fragment = fragment.split("?", 1)[0] + "?..."
    query = "..." if parts.query else ""
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, fragment))


async def safe_page_title(page: Page) -> str:
    try:
        return (await page.title())[:120]
    except Exception:
        return ""


async def log_navigation_state(
    page: Page,
    *,
    step: str,
    attempt: int,
    expected: str,
    reason: str = "",
    level: str = "info",
) -> None:
    title = await safe_page_title(page)
    message = (
        "Income Tax navigation | step={} attempt={} expected={} actual_url={} title={} reason={}"
    )
    log_fn = logger.warning if level == "warning" else logger.info
    log_fn(message, step, attempt, expected, _safe_page_url(page), title, reason)
    if level == "warning":
        await maybe_capture_debug_screenshot(page, step=step, reason=reason)


async def maybe_capture_debug_screenshot(page: Page, *, step: str, reason: str) -> None:
    if str(os.getenv(INCOME_TAX_DEBUG_SCREENSHOTS_ENV, "")).strip().lower() not in {"1", "true", "yes", "on"}:
        return
    try:
        safe_step = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in step)[:48] or "step"
        safe_reason = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in reason)[:48] or "reason"
        folder = logs_root() / "income-tax" / "debug"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{safe_step}_{safe_reason}_{int(asyncio.get_running_loop().time() * 1000)}.png"
        await page.screenshot(path=str(target), full_page=False)
        logger.info("Income Tax debug screenshot captured: {}", target)
    except Exception as exc:
        logger.debug("Income Tax debug screenshot skipped: {}", _navigation_exception_hint(exc))


async def bounded_navigation_backoff(page: Page, attempt: int, *, reason: str = "") -> None:
    low, high = MENU_FIRST_BACKOFF_MS if attempt <= 1 else MENU_SECOND_BACKOFF_MS
    delay_ms = random.randint(low, high)
    logger.info("Income Tax navigation backoff: {}ms after attempt {} ({})", delay_ms, attempt, reason)
    await page.wait_for_timeout(delay_ms)


async def ensure_efiling_ready(page: Page, expected_pan: str = "") -> tuple[bool, str]:
    page = await efiling_page_for(page)
    if page.is_closed():
        return False, "Income Tax browser page is closed. Start login again."
    if EFILING_LOGIN_FRAGMENT in page.url.lower():
        return False, "Income Tax login is not complete. Finish login in the browser, then retry."
    if EFILING_DASHBOARD_FRAGMENT not in page.url.lower():
        await page.goto("https://eportal.incometax.gov.in/iec/foservices/#/dashboard", wait_until="commit")
    await _dismiss_logout_confirmation_if_present(page)
    if expected_pan and not await _page_contains_pan(page, expected_pan):
        return False, "Income Tax dashboard is open for a different PAN. Log out or open the selected client's Income Tax login, then retry."
    if await _responsive_dashboard_ready(page):
        return True, ""
    try:
        await wait_for_portal_idle(page, description="e-filing dashboard")
        efile_menu = page.get_by_role("menuitem", name="e-File", exact=True)
        try:
            await efile_menu.wait_for(state="visible", timeout=2_500)
        except PlaywrightTimeoutError:
            hamburger = page.locator("mat-icon[aria-label='Toggle navigation']").first
            await hamburger.wait_for(state="visible", timeout=PORTAL_SELECTOR_WAIT_MS)
            return True, ""
        if not await efile_menu.first.is_enabled():
            return False, "Income Tax dashboard is visible, but the e-File menu is not ready yet."
    except PlaywrightTimeoutError:
        return False, "Income Tax dashboard is not ready. Finish/recover the browser session, then retry."
    return True, ""


async def _responsive_dashboard_ready(page: Page) -> bool:
    try:
        hamburger = page.locator("button:has(mat-icon:has-text('menu')), mat-icon:has-text('menu')").first
        if not await hamburger.count():
            return False
        await hamburger.wait_for(state="visible", timeout=1_000)
        return True
    except Exception:
        return False


async def _dismiss_logout_confirmation_if_present(page: Page) -> None:
    dialog = page.locator("text=Are you sure you want to Logout?").first
    try:
        if not await dialog.count() or not await dialog.is_visible(timeout=1_000):
            return
        no_button = page.get_by_role("button", name=re.compile(r"^No$", re.IGNORECASE)).last
        await no_button.click(timeout=3_000)
        logger.info("Income Tax portal dismissed stray logout confirmation")
    except Exception:
        logger.debug("Income Tax portal logout confirmation dismiss was not needed or failed")


async def efiling_page_for(page: Page) -> Page:
    if not page.is_closed() and EFILING_HOST in page.url:
        return page
    for candidate in page.context.pages:
        if not candidate.is_closed() and EFILING_HOST in candidate.url:
            return candidate
    return await page.context.new_page()


async def _page_contains_pan(page: Page, expected_pan: str) -> bool:
    clean_pan = str(expected_pan or "").strip().lower()
    if not clean_pan:
        return True
    try:
        body_text = (await page.locator("body").inner_text(timeout=2_000)).lower()
    except Exception:
        return False
    return clean_pan in body_text


async def open_income_tax_returns_menu(page: Page) -> None:
    from Incometax.efile_menu import open_efile_income_tax_returns_menu

    await open_efile_income_tax_returns_menu(page)


async def hover_income_tax_returns_menu(page: Page) -> None:
    from Incometax.efile_menu import open_efile_income_tax_returns_menu

    await open_efile_income_tax_returns_menu(page)


async def wait_for_visible(locator, description: str, timeout_ms: int = PORTAL_SELECTOR_WAIT_MS):
    try:
        await locator.first.wait_for(state="visible", timeout=timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise RuntimeError(f"Income Tax portal did not show {description} within {timeout_ms // 1000} seconds.") from exc
    return locator.first


async def wait_for_portal_idle(
    page: Page,
    *,
    description: str = "Income Tax portal",
    timeout_ms: int = PORTAL_IDLE_WAIT_MS,
) -> None:
    deadline = asyncio.get_running_loop().time() + (timeout_ms / 1000)
    busy = page.locator(PORTAL_BUSY_OVERLAY_SELECTOR)
    logged_busy = False
    last_count = 0
    while asyncio.get_running_loop().time() < deadline:
        try:
            last_count = await busy.evaluate_all(
                "(nodes) => nodes.filter((node) => {"
                "const style = window.getComputedStyle(node);"
                "const rect = node.getBoundingClientRect();"
                "return style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;"
                "}).length"
            )
        except Exception:
            return
        if last_count <= 0:
            if logged_busy:
                logger.info("Income Tax portal idle: {}", description)
            return
        if not logged_busy:
            logger.info("Income Tax portal busy: waiting for {} loader/backdrop to clear", description)
            logged_busy = True
        await page.wait_for_timeout(PORTAL_BUSY_CHECK_INTERVAL_MS)
    raise RuntimeError(
        f"Income Tax portal stayed busy while waiting for {description} for {timeout_ms // 1000} seconds "
        f"({last_count} visible loader/backdrop element(s))."
    )


async def click_when_ready(
    page: Page,
    locator,
    description: str,
    *,
    timeout_ms: int = PORTAL_SELECTOR_WAIT_MS,
    force: bool = False,
    flaky: bool = False,
) -> None:
    deadline = asyncio.get_running_loop().time() + (timeout_ms / 1000)
    last_error: Exception | None = None
    while asyncio.get_running_loop().time() < deadline:
        try:
            await wait_for_portal_idle(page, description=description, timeout_ms=max(PORTAL_CLICK_RETRY_INTERVAL_MS, timeout_ms))
            target = await wait_for_visible(locator, description, timeout_ms=PORTAL_CLICK_RETRY_INTERVAL_MS)
            if flaky:
                await human_click(page, target)
            else:
                await target.click(force=force, timeout=PORTAL_CLICK_RETRY_INTERVAL_MS)
            logger.info("Income Tax portal click: {}", description)
            return
        except Exception as exc:
            last_error = exc
            await page.wait_for_timeout(PORTAL_CLICK_RETRY_INTERVAL_MS)
    raise RuntimeError(f"Income Tax portal could not click {description} within {timeout_ms // 1000} seconds.") from last_error


async def first_page_by_host(context: BrowserContext, host_fragment: str) -> Page | None:
    for page in context.pages:
        if host_fragment in page.url:
            return page
    return None
