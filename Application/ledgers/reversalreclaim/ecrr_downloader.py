"""Electronic Credit Reversal and Re-claimed Statement (ECRR) downloader.

Navigates to the GST portal ECRR detailed page, splits the requested date
range into exact monthwise windows, and downloads each month as CSV.

Navigation path (post-login):
    Services -> Ledgers -> Electronic Credit Reversal and Re-claimed Statement
    -> summary page: /returns/auth/ledger/revreclaimstmt
    -> detailed page: /returns/auth/ledger/revreclaimdetledger
"""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Tuple

from loguru import logger

from Application.ledgers.shared.date_ranges import (
    build_ledger_filename,
    chunk_date_range,
    fy_from_date,
)
from Application.ledgers.shared.navigation import (
    LedgerNavigationConfig,
    navigate_to_ledger_detail,
)
from Application.path_layout import ledger_fy_dir

if TYPE_CHECKING:
    from playwright.async_api import Page


MONTHS_PER_CHUNK = 1
DATE_FMT_PORTAL = "%d/%m/%Y"
ECRR_DETAIL_URL_FRAGMENT = "returns/auth/ledger/revreclaimdetledger"
ECRR_ENTRY_URL_FRAGMENT = "returns/auth/ledger/revreclaimstmt"
ECRR_RETURN_TYPE = "ECRR"
ECRR_INTRODUCTION_DATE = date(2023, 8, 31)

SEL_FROM_DATE = "#sumlg_frdt"
SEL_TO_DATE = "#sumlg_todt"
SEL_EXCEL_BUTTON = 'button:has-text("Save as Excel")'
SEL_DATA_TABLE = "table.table.tbl.inv.table-bordered"
SEL_NAV_SERVICES_BUTTON = 'button:has-text("Services")'
SEL_NAV_SERVICES_ANCHOR = 'a.dropdown-toggle:has-text("Services")'
SEL_NAV_LEDGERS = 'a[href*="/services/auth/quicklinks/ledgers"]'
SEL_NAV_ECRR = 'a[href*="/returns/auth/ledger/revreclaimstmt"]'
SEL_ENTRY_TO_DETAIL_ECRR = 'a[href*="/returns/auth/ledger/revreclaimdetledger"]'


def normalize_ecrr_date_range(start: date, end: date) -> Optional[Tuple[date, date]]:
    """Limit an ECRR request to the portal's inclusive introduction date."""
    if start > end or end < ECRR_INTRODUCTION_DATE:
        return None
    return max(start, ECRR_INTRODUCTION_DATE), end


async def navigate_to_ecrr(page: Page, *, timeout_ms: int = 10_000) -> bool:
    config = LedgerNavigationConfig(
        log_prefix="[ECRR]",
        detail_url_fragment=ECRR_DETAIL_URL_FRAGMENT,
        entry_url_fragment=ECRR_ENTRY_URL_FRAGMENT,
        menu_link_name="Electronic Credit Reversal and Re-claimed Statement",
        entry_link_name="Electronic Credit Reversal and Re-claimed Statement",
        nav_link_selector=SEL_NAV_ECRR,
        entry_link_selector=SEL_ENTRY_TO_DETAIL_ECRR,
        services_button_selector=SEL_NAV_SERVICES_BUTTON,
        services_anchor_selector=SEL_NAV_SERVICES_ANCHOR,
        ledgers_selector=SEL_NAV_LEDGERS,
    )
    return await navigate_to_ledger_detail(page, config, timeout_ms=timeout_ms)


async def _fill_date(page: Page, selector: str, value: str) -> None:
    """Clear and fill a date input in the Angular form."""
    loc = page.locator(selector)
    await loc.click(timeout=5000)
    await asyncio.sleep(0.15)
    await loc.click(click_count=3, timeout=3000)
    await asyncio.sleep(0.1)
    await page.keyboard.type(value, delay=30)
    await asyncio.sleep(0.1)
    await page.keyboard.press("Tab")
    await asyncio.sleep(0.2)


async def download_ecrr_chunk(
    page: Page,
    start: date,
    end: date,
    target_dir: Path,
    *,
    timeout_sec: float = 30.0,
) -> Optional[Path]:
    """Download one ECRR month for the given date range."""
    normalized_range = normalize_ecrr_date_range(start, end)
    if normalized_range is None:
        logger.info("[ECRR] Skipping range before the 31/08/2023 introduction date")
        return None
    start, end = normalized_range
    from_str = start.strftime(DATE_FMT_PORTAL)
    to_str = end.strftime(DATE_FMT_PORTAL)
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"[ECRR] Month {from_str} -> {to_str}")

    await _fill_date(page, SEL_FROM_DATE, from_str)
    await _fill_date(page, SEL_TO_DATE, to_str)

    await page.get_by_role("button", name="GO").click(timeout=8000)
    await page.wait_for_load_state("networkidle")
    await asyncio.sleep(1.5)

    try:
        await page.locator(SEL_DATA_TABLE).wait_for(state="visible", timeout=15000)
    except Exception as exc:
        logger.warning(f"[ECRR] Data table not visible for {from_str} -> {to_str}: {exc}")
        return None

    excel_btn = page.locator(SEL_EXCEL_BUTTON)
    if await excel_btn.count() == 0:
        excel_btn = page.locator('button:has-text("Save As Excel"), button#excel')
    if await excel_btn.count() == 0:
        logger.warning("[ECRR] Save as Excel button not found")
        return None

    save_path = target_dir / build_ledger_filename(ECRR_RETURN_TYPE, start, end)
    try:
        async with page.expect_download(timeout=int(timeout_sec * 1000)) as dl_info:
            await excel_btn.first.click(timeout=8000)
        download = await dl_info.value
        await download.save_as(str(save_path))
        if save_path.exists() and save_path.stat().st_size > 0:
            logger.info(f"[ECRR] Saved: {save_path} ({save_path.stat().st_size:,} bytes)")
            return save_path
        logger.warning(f"[ECRR] File empty or missing after save: {save_path}")
    except Exception as exc:
        logger.error(f"[ECRR] Download failed for {from_str}->{to_str}: {exc}")
    return None


async def download_ecrr(
    page: Page,
    start_date: date,
    end_date: date,
    output_dir: Path,
    *,
    navigate: bool = True,
    progress_callback=None,
) -> List[Path]:
    """Download the full ECRR for a date range using monthly windows."""
    normalized_range = normalize_ecrr_date_range(start_date, end_date)
    if normalized_range is None:
        logger.info("[ECRR] Skipping range before the 31/08/2023 introduction date")
        return []
    start_date, end_date = normalized_range

    if navigate:
        ok = await navigate_to_ecrr(page)
        if not ok:
            raise RuntimeError("Could not navigate to ECRR page")

    chunks = chunk_date_range(start_date, end_date)
    total = len(chunks)
    logger.info(f"[ECRR] {total} month(s) to download for {start_date} -> {end_date}")

    saved: List[Path] = []
    for idx, (c_start, c_end) in enumerate(chunks, 1):
        msg = (
            f"[ECRR] Downloading month {idx}/{total}: "
            f"{c_start.strftime(DATE_FMT_PORTAL)} -> {c_end.strftime(DATE_FMT_PORTAL)}"
        )
        logger.info(msg)
        if progress_callback:
            try:
                progress_callback(msg)
            except Exception:
                pass
        result = await download_ecrr_chunk(page, c_start, c_end, output_dir)
        if result:
            saved.append(result)
        if idx < total:
            await asyncio.sleep(0.8)

    logger.info(f"[ECRR] Finished: {len(saved)}/{total} monthly file(s) saved")
    return saved


async def download_ecrr_for_fy(
    page: Page,
    fy: str,
    output_base: Path,
    gstin_folder: str,
    *,
    end_override: Optional[date] = None,
    navigate: bool = True,
    progress_callback=None,
) -> List[Path]:
    """Download ECRR for a full FY using the standard ledger layout."""
    start_year = int(fy.split("-")[0])
    start_date = date(start_year, 4, 1)
    default_end = date(start_year + 1, 3, 31)
    end_date = min(end_override, default_end) if end_override else default_end

    normalized_range = normalize_ecrr_date_range(start_date, end_date)
    if normalized_range is None:
        logger.info("[ECRR] Skipping FY before the 31/08/2023 introduction date")
        return []
    start_date, end_date = normalized_range

    target_dir = ledger_fy_dir(output_base, gstin_folder, ECRR_RETURN_TYPE, fy)
    target_dir.mkdir(parents=True, exist_ok=True)
    return await download_ecrr(
        page,
        start_date,
        end_date,
        target_dir,
        navigate=navigate,
        progress_callback=progress_callback,
    )
