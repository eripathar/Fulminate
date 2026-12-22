from __future__ import annotations

import asyncio
from typing import Iterable

from loguru import logger
from Application.browser_core.portal_health import ensure_portal_healthy


_GSTR2B_CARD_SELECTORS = (
    'xpath=(//*[contains(normalize-space(.),"Auto - drafted ITC Statement") and contains(normalize-space(.),"GSTR2B")]//*[self::button or self::a][contains(normalize-space(.),"Download")])[1]',
    'xpath=//p[@class="inv" and contains(normalize-space(.),"Auto - drafted ITC Statement")]/following::*[self::button or self::a][contains(normalize-space(.),"Download")][1]',
)

_GSTR1_CARD_SELECTORS = (
    'xpath=//div[@data-ng-if="x.return_ty==\'GSTR1\'"]//*[self::button or self::a][contains(normalize-space(.),"VIEW") and not(contains(normalize-space(.),"SUMMARY"))]',
    '//text()[contains(., "GSTR1")]/ancestor::div[contains(@class,"card") or contains(@class,"rtn")]//*[self::button or self::a][contains(normalize-space(.), "VIEW") and not(contains(normalize-space(.), "SUMMARY"))]',
    '//text()[contains(., "Details of outward supplies")]/ancestor::div[1]//*[self::button or self::a][contains(normalize-space(.), "VIEW")]',
)

_GSTR3B_CARD_SELECTORS = (
    'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//*[@data-ng-click="downloadGSTR3Bpdf()"]',
    'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//*[self::button or self::a][contains(normalize-space(.),"VIEW GSTR3B")]',
    'button[data-ng-click="downloadGSTR3Bpdf()"]',
    'button:has-text("VIEW GSTR3B")',
)


async def _settle_page(session, *, timeout_ms: int = 8000) -> None:
    page = getattr(session, "page", None)
    if not page:
        return

    try:
        await page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except Exception as net_err:
        logger.debug(f"Returns dashboard settle networkidle fallback: {net_err}")
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
        except Exception as dom_err:
            logger.debug(f"Returns dashboard settle domcontentloaded fallback: {dom_err}")
    await asyncio.sleep(0.25)


async def _any_selector_present(session, selectors: Iterable[str]) -> bool:
    page = getattr(session, "page", None)
    if not page:
        return False

    for selector in selectors:
        try:
            if await page.locator(selector).count() > 0:
                logger.debug(f"Returns dashboard card detected with selector: {selector}")
                return True
        except Exception:
            continue
    return False


async def _wait_for_loaded_cards(session, *, timeout_sec: float = 8.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.1, float(timeout_sec))
    while True:
        if await returns_dashboard_has_loaded_cards(session):
            return True
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(0.25)


async def returns_dashboard_has_loaded_cards(session) -> bool:
    """Return True only when the searched returns dashboard has actionable cards loaded."""
    page = getattr(session, "page", None)
    if not page:
        return False

    checks = (
        ("GSTR2B", _GSTR2B_CARD_SELECTORS),
        ("GSTR1", _GSTR1_CARD_SELECTORS),
        ("GSTR3B", _GSTR3B_CARD_SELECTORS),
    )

    for label, selectors in checks:
        if await _any_selector_present(session, selectors):
            logger.info(f"Returns dashboard searched state detected via {label} card action")
            return True

    return False


async def rerun_returns_search(session) -> None:
    """Re-run the returns dashboard search using stored selection state."""
    financial_year = getattr(session, "_current_fy", None)
    quarter = getattr(session, "_current_quarter", None)
    period_label = getattr(session, "_current_period_label", None)

    missing = []
    if not financial_year:
        missing.append("_current_fy")
    if not quarter:
        missing.append("_current_quarter")
    if not period_label:
        missing.append("_current_period_label")
    if missing:
        raise RuntimeError(
            "Cannot rerun returns search; missing session state: " + ", ".join(missing)
        )

    logger.info(
        f"Re-running returns search with FY={financial_year}, quarter={quarter}, period={period_label}"
    )
    await session.set_period_and_search(financial_year, quarter, period_label)

    if not await _wait_for_loaded_cards(session, timeout_sec=8.0):
        raise RuntimeError("Returns search completed but searched dashboard cards did not load")


async def restore_returns_dashboard_state(
    session,
    *,
    history_steps: int,
    require_cards: bool = True,
) -> bool:
    """Restore the searched returns dashboard state after a detail/download flow."""
    page = getattr(session, "page", None)
    if not page:
        raise RuntimeError("Browser page not available for returns dashboard restore")

    steps = max(1, abs(int(history_steps or 1)))
    logger.info(f"Restoring returns dashboard state via history.go(-{steps})")

    history_error = None
    try:
        await page.evaluate(f"window.history.go(-{steps})")
        await _settle_page(session)
        await ensure_portal_healthy(
            session,
            label="returns dashboard history restore",
            retries=2,
            before_retry=lambda: session.navigate_to_returns(force_full=True),
            settle_timeout_ms=6000,
        )
        if not require_cards or await _wait_for_loaded_cards(session, timeout_sec=6.0):
            logger.info("Returns dashboard state restored via browser history")
            return True
        logger.warning("History restore landed without searched dashboard cards; falling back to re-search")
    except Exception as exc:
        history_error = exc
        logger.warning(f"History restore failed, falling back to full dashboard recovery: {exc}")

    try:
        await session.navigate_to_returns(force_full=True)
        await _settle_page(session)
        await ensure_portal_healthy(
            session,
            label="returns dashboard full restore",
            retries=2,
            before_retry=lambda: session.navigate_to_returns(force_full=True),
            settle_timeout_ms=6000,
        )
        if require_cards:
            await rerun_returns_search(session)
        logger.info("Returns dashboard state restored via full navigation and re-search")
        return True
    except Exception as exc:
        detail = f"history restore error: {history_error}; " if history_error else ""
        raise RuntimeError(
            f"Could not restore searched returns dashboard state ({detail}fallback error: {exc})"
        ) from exc
