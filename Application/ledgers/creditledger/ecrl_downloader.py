"""Electronic Credit Ledger (ECrL) downloader.

Navigates to the GST portal ECrL detailed-ledger page, splits the requested date
range into exact monthwise windows, and downloads each month as CSV
(the portal labels the button "Save as Excel" but delivers CSV).


Verified selectors (return.gst.gov.in):
    From date:       input#sumlg_frdt      (DD/MM/YYYY)
    To date:         input#sumlg_todt      (DD/MM/YYYY)
  GO button:       page.get_by_role("button", name="GO")  (role-based selector)
    Save as Excel:   button:has-text("Save As Excel")
  Data table:      table.table.tbl.inv.table-bordered
  Back button:     button:has-text("Back")

Navigation path (post-login):
    Services -> Ledgers -> Electronic Credit Ledger
    -> summary page: /returns/auth/ledger/itcledger
    -> detailed page: /returns/auth/ledger/detailedledger
"""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

from loguru import logger
from Application.path_layout import ledger_fy_dir
from Application.ledgers.shared.date_ranges import (
    build_ledger_filename,
    chunk_date_range,
    fy_from_date,
)
from Application.ledgers.shared.navigation import (
    LedgerNavigationConfig,
    navigate_to_ledger_detail,
)

if TYPE_CHECKING:
    from playwright.async_api import Page

# ------ Portal constants ------------------------------------------------------------------------------------------------------------------------------------------------------
MONTHS_PER_CHUNK = 1
DATE_FMT_PORTAL = "%d/%m/%Y"  # DD/MM/YYYY
ECRL_DETAIL_URL_FRAGMENT = "returns/auth/ledger/detailedledger"
ECRL_ENTRY_URL_FRAGMENT = "returns/auth/ledger/itcledger"
ECRL_RETURN_TYPE = "ECrL"

# ------ Fixed selectors (verified on live page) ---------------------------------------------------------------------------------
SEL_FROM_DATE = "#sumlg_frdt"
SEL_TO_DATE = "#sumlg_todt"
# GO button uses page.get_by_role("button", name="GO") - role-based selector
SEL_EXCEL_BUTTON = 'button:has-text("Save As Excel")'
SEL_DATA_TABLE = "table.table.tbl.inv.table-bordered"
SEL_BACK_BUTTON = "button:has-text('Back')"

# ------ Navigation selectors (URL-anchored to avoid strict-mode ambiguity) ---
SEL_NAV_SERVICES_BUTTON = 'button:has-text("Services")'
SEL_NAV_SERVICES_ANCHOR = 'a.dropdown-toggle:has-text("Services")'
SEL_NAV_LEDGERS = 'a[href*="/services/auth/quicklinks/ledgers"]'
SEL_NAV_ECRL = 'a[href*="/returns/auth/ledger/itcledger"]'
SEL_ENTRY_TO_DETAIL_ECRL = 'a[href*="/returns/auth/ledger/detailedledger"]'

# ------ Core downloader ------------------------------------------------------------------------------------------------------------------------------------------------------

async def navigate_to_ecrl(page: Page, *, timeout_ms: int = 10_000) -> bool:
    config = LedgerNavigationConfig(
        log_prefix="[ECrL]",
        detail_url_fragment=ECRL_DETAIL_URL_FRAGMENT,
        entry_url_fragment=ECRL_ENTRY_URL_FRAGMENT,
        menu_link_name="Electronic Credit Ledger",
        entry_link_name="Electronic Credit Ledger",
        nav_link_selector=SEL_NAV_ECRL,
        entry_link_selector=SEL_ENTRY_TO_DETAIL_ECRL,
        services_button_selector=SEL_NAV_SERVICES_BUTTON,
        services_anchor_selector=SEL_NAV_SERVICES_ANCHOR,
        ledgers_selector=SEL_NAV_LEDGERS,
    )
    return await navigate_to_ledger_detail(page, config, timeout_ms=timeout_ms)


async def _fill_date(page: Page, selector: str, value: str) -> None:
    """Clear and fill a date input using triple-click + type (works on Angular inputs)."""
    loc = page.locator(selector)
    await loc.click(timeout=5000)
    await asyncio.sleep(0.15)
    # Triple-click to select all existing text
    await loc.click(click_count=3, timeout=3000)
    await asyncio.sleep(0.1)
    await page.keyboard.type(value, delay=30)
    await asyncio.sleep(0.1)
    # Tab away to trigger Angular change detection
    await page.keyboard.press("Tab")
    await asyncio.sleep(0.2)


async def download_ecrl_chunk(
    page: Page,
    start: date,
    end: date,
    target_dir: Path,
    *,
    timeout_sec: float = 30.0,
) -> Optional[Path]:
    """Download one ECrL month for the given date range.

    Assumes the page is already on the ECrL detailed-ledger page.
    Returns the saved filepath, or None on failure.
    """
    from_str = start.strftime(DATE_FMT_PORTAL)
    to_str = end.strftime(DATE_FMT_PORTAL)
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"[ECrL] Month {from_str} --- {to_str}")

    # 1. Fill from-date
    await _fill_date(page, SEL_FROM_DATE, from_str)

    # 2. Fill to-date
    await _fill_date(page, SEL_TO_DATE, to_str)

    # 3. Click GO using role-based selector (more reliable than CSS)
    await page.get_by_role("button", name="GO").click(timeout=8000)
    await page.wait_for_load_state("networkidle")
    await asyncio.sleep(1.5)

    # 4. Wait for data table OR "No records found"
    try:
        await page.locator(SEL_DATA_TABLE).wait_for(state="visible", timeout=15000)
        logger.info("[ECrL] Data table loaded")
    except Exception:
        # Check for "No records found" or similar
        body_text = await page.text_content("body") or ""
        if "no record" in body_text.lower():
            logger.info(f"[ECrL] No records for {from_str} --- {to_str}")
            return None
        logger.warning(f"[ECrL] No data table found for {from_str} --- {to_str}")
        return None

    # 5. Click Save as Excel and intercept download
    excel_btn = page.locator(SEL_EXCEL_BUTTON)
    if await excel_btn.count() == 0:
        # Fallback for portal variants
        excel_btn = page.locator('button:has-text("Save as Excel"), button#excel')
    if await excel_btn.count() == 0:
        logger.warning("[ECrL] Save as Excel button not found")
        return None

    filepath: Optional[Path] = None
    filename = build_ledger_filename(ECRL_RETURN_TYPE, start, end)
    save_path = target_dir / filename

    try:
        async with page.expect_download(timeout=int(timeout_sec * 1000)) as dl_info:
            await excel_btn.click(timeout=8000)
        download = await dl_info.value
        await download.save_as(str(save_path))

        if save_path.exists() and save_path.stat().st_size > 0:
            filepath = save_path
            logger.info(f"[ECrL] Saved: {save_path} ({save_path.stat().st_size:,} bytes)")
        else:
            logger.warning(f"[ECrL] File empty or missing after save: {save_path}")
    except Exception as e:
        logger.error(f"[ECrL] Download failed for {from_str}---{to_str}: {e}")

    return filepath


async def download_ecrl(
    page: Page,
    start_date: date,
    end_date: date,
    output_dir: Path,
    *,
    navigate: bool = True,
    progress_callback=None,
) -> List[Path]:
    """Download the full ECrL for a date range, auto-chunking into monthly windows.

    Args:
        page:              Playwright Page (must be logged in).
        start_date:        Start of the date range (inclusive).
        end_date:          End of the date range (inclusive).
        output_dir:        Directory to save monthly CSVs into.
        navigate:          If True, navigate to the ECrL page first.
        progress_callback: Optional callable(msg: str) for UI status updates.

    Returns:
        List of saved file paths (may be empty if no records).
    """
    if navigate:
        ok = await navigate_to_ecrl(page)
        if not ok:
            raise RuntimeError("Could not navigate to Electronic Credit Ledger page")

    chunks = chunk_date_range(start_date, end_date)
    total = len(chunks)
    logger.info(f"[ECrL] {total} month(s) to download for {start_date} --- {end_date}")

    saved: List[Path] = []
    for idx, (c_start, c_end) in enumerate(chunks, 1):
        msg = f"[ECrL] Downloading month {idx}/{total}: {c_start.strftime(DATE_FMT_PORTAL)} --- {c_end.strftime(DATE_FMT_PORTAL)}"
        logger.info(msg)
        if progress_callback:
            try:
                progress_callback(msg)
            except Exception:
                pass

        result = await download_ecrl_chunk(page, c_start, c_end, output_dir)
        if result:
            saved.append(result)

        # Brief pause between months to let portal settle
        if idx < total:
            await asyncio.sleep(0.8)

    logger.info(f"[ECrL] Finished: {len(saved)}/{total} monthly file(s) saved")
    return saved


async def download_ecrl_for_fy(
    page: Page,
    fy: str,
    output_base: Path,
    gstin_folder: str,
    *,
    end_override: Optional[date] = None,
    navigate: bool = True,
    progress_callback=None,
) -> List[Path]:
    """Download ECrL for an entire financial year, with proper folder structure.

    Args:
        page:              Playwright Page (must be logged in).
        fy:                Financial year string e.g. "2025-26".
        output_base:       Root Downloads directory.
        gstin_folder:      GSTIN_TradeName folder name.
        end_override:      Optional end-date override (e.g. today's date if FY is current).
        navigate:          If True, navigate to ECrL page first.
        progress_callback: Optional callable(msg: str) for UI status updates.

    Returns:
        List of saved file paths.
    """
    start_year = int(fy.split("-")[0])
    start_date = date(start_year, 4, 1)
    default_end = date(start_year + 1, 3, 31)
    end_date = min(end_override, default_end) if end_override else default_end

    # Build download dir: Downloads/<GSTIN_Name>/Ledgers/ECrL/<FY>/
    target_dir = ledger_fy_dir(output_base, gstin_folder, ECRL_RETURN_TYPE, fy)
    target_dir.mkdir(parents=True, exist_ok=True)

    return await download_ecrl(
        page,
        start_date,
        end_date,
        target_dir,
        navigate=navigate,
        progress_callback=progress_callback,
    )



