from __future__ import annotations

import asyncio
from dataclasses import dataclass

from loguru import logger


@dataclass(frozen=True)
class LedgerNavigationConfig:
    log_prefix: str
    detail_url_fragment: str
    entry_url_fragment: str
    menu_link_name: str
    entry_link_name: str
    nav_link_selector: str
    entry_link_selector: str
    services_button_selector: str = 'button:has-text("Services")'
    services_anchor_selector: str = 'a.dropdown-toggle:has-text("Services")'
    ledgers_selector: str = 'a[href*="/services/auth/quicklinks/ledgers"]'


async def _open_detail_from_entry(page, config: LedgerNavigationConfig, timeout_ms: int) -> bool:
    try:
        await page.get_by_role("link", name=config.entry_link_name, exact=True).click(timeout=timeout_ms)
    except Exception:
        try:
            await page.locator(config.entry_link_selector).first.click(timeout=timeout_ms)
        except Exception as exc:
            logger.error(f"{config.log_prefix} Failed opening detailed page from summary: {exc}")
            return False
    await page.wait_for_load_state("networkidle")
    await asyncio.sleep(1.2)
    return config.detail_url_fragment in page.url


async def navigate_to_ledger_detail(page, config: LedgerNavigationConfig, *, timeout_ms: int = 10_000) -> bool:
    current = page.url
    if config.detail_url_fragment in current:
        logger.info(f"{config.log_prefix} Already on detailed ledger page")
        return True

    if config.entry_url_fragment in current:
        logger.info(f"{config.log_prefix} On summary page; opening detailed page...")
        return await _open_detail_from_entry(page, config, timeout_ms)

    logger.info(f"{config.log_prefix} Navigating: Services -> Ledgers -> {config.menu_link_name}")

    if "/services/auth/quicklinks/ledgers" not in current:
        try:
            services_btn = page.locator(config.services_button_selector)
            if await services_btn.count() > 0:
                await services_btn.first.click(timeout=timeout_ms)
            else:
                await page.locator(config.services_anchor_selector).first.click(timeout=timeout_ms)
        except Exception as exc:
            logger.error(f"{config.log_prefix} Step 1 failed (Services dropdown): {exc}")
            return False

        await asyncio.sleep(1.0)

        try:
            await page.get_by_role("link", name="Ledgers", exact=True).click(timeout=timeout_ms)
        except Exception:
            try:
                await page.locator(config.ledgers_selector).first.click(timeout=timeout_ms)
            except Exception as exc:
                logger.error(f"{config.log_prefix} Step 2 failed (Ledgers link): {exc}")
                return False

        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(1.0)

    try:
        await page.get_by_role("link", name=config.menu_link_name, exact=True).click(timeout=timeout_ms)
    except Exception:
        try:
            await page.locator(config.nav_link_selector).first.click(timeout=timeout_ms)
        except Exception as exc:
            logger.error(f"{config.log_prefix} Step 3 failed ({config.menu_link_name} link): {exc}")
            return False

    await page.wait_for_load_state("networkidle")
    await asyncio.sleep(1.2)

    if config.entry_url_fragment in page.url and config.detail_url_fragment not in page.url:
        logger.info(f"{config.log_prefix} Opening detailed ledger link from summary page...")
        return await _open_detail_from_entry(page, config, timeout_ms)

    return config.detail_url_fragment in page.url
