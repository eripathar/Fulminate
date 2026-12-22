from __future__ import annotations

from typing import TYPE_CHECKING

from loguru import logger
import re
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from Incometax.download_helpers import portal_download_folder, save_download
from Incometax.efile_menu import (
    click_income_tax_returns_submenu_item,
    income_tax_returns_submenu_item,
    responsive_efiling_ready,
)
from Incometax.models import IncomeTaxDownloadedFile
from Incometax.portal_helpers import (
    bounded_navigation_backoff,
    ensure_efiling_ready,
    log_navigation_state,
    click_when_ready,
    wait_for_visible,
)

if TYPE_CHECKING:
    from Incometax.basic_data import BasicDataDownloadContext

PREFILL_URL_FRAGMENT = "/dashboard/downloadPreFilledData"
PREFILL_DASHBOARD_URL = "https://eportal.incometax.gov.in/iec/foservices/#/dashboard"
PREFILL_DOWNLOAD_RETRIES = 2
PREFILL_OPEN_ATTEMPTS = 2
PREFILL_MENU_RE = re.compile(r"Download\s+Pre-?Filled\s+Data", re.IGNORECASE)


async def download_prefill(ctx: "BasicDataDownloadContext") -> list[IncomeTaxDownloadedFile]:
    logger.info("Income Tax prefill: start for AY {}", ctx.assessment_year)
    page = await open_prefill_tab_or_page(ctx)
    files = await run_prefill_download_on_verified_page(ctx, page)
    logger.info("Income Tax prefill: completed")
    return files


async def open_prefill_tab_or_page(ctx: "BasicDataDownloadContext") -> Page:
    ok, message = await ensure_efiling_ready(ctx.page)
    if not ok:
        if not await responsive_efiling_ready(ctx.page, ctx.pan):
            raise RuntimeError(message)
        logger.info("Income Tax prefill: e-Filing dashboard confirmed via responsive menu and PAN")

    await _open_prefill_page(ctx.page)
    return ctx.page


async def run_prefill_download_on_verified_page(
    ctx: "BasicDataDownloadContext",
    page: Page,
) -> list[IncomeTaxDownloadedFile]:
    await _select_assessment_year(page, ctx.assessment_year)
    folder = ctx.folder_for("Prefill")

    last_error = ""
    for _attempt in range(PREFILL_DOWNLOAD_RETRIES):
        try:
            await _assert_prefill_page(page=page, attempt=_attempt + 1)
            async with portal_download_folder(page, folder):
                async with page.expect_download(timeout=90_000) as pending:
                    logger.info("Income Tax prefill: clicking download")
                    await click_when_ready(page, _prefill_download_button(page), "prefill download button", flaky=True)
                saved = await save_download(await pending.value, folder, "prefill_json")
            return [saved]
        except PlaywrightTimeoutError as exc:
            last_error = str(exc)
            await page.wait_for_timeout(1_000)

    raise RuntimeError(
        "The Income Tax portal did not produce the pre-filled JSON after retrying. "
        "Keep the selected year page open and retry."
    ) from RuntimeError(last_error)


async def _open_prefill_page(page) -> None:
    last_reason = ""
    for attempt in range(1, PREFILL_OPEN_ATTEMPTS + 1):
        if PREFILL_URL_FRAGMENT not in page.url:
            await _open_prefill_menu(page)
            logger.info("Income Tax prefill page URL after menu click: {}", page.url)
        try:
            await _assert_prefill_page(page=page, attempt=attempt)
            return
        except RuntimeError as exc:
            last_reason = str(exc)
            await log_navigation_state(
                page,
                step="open_prefill_page",
                attempt=attempt,
                expected=PREFILL_URL_FRAGMENT,
                reason=last_reason,
                level="warning",
            )
            if attempt < PREFILL_OPEN_ATTEMPTS:
                await _recover_to_dashboard(page)
                await bounded_navigation_backoff(page, attempt, reason="prefill wrong destination")
    raise RuntimeError(last_reason or f"Income Tax portal opened an unexpected page instead of Download Prefilled Data: {page.url}")


async def _open_prefill_menu(page) -> None:
    await click_income_tax_returns_submenu_item(page, PREFILL_MENU_RE, "Download Pre-Filled Data menu item")
    await page.wait_for_load_state("domcontentloaded", timeout=15_000)


async def _assert_prefill_page(*, page, attempt: int) -> None:
    if PREFILL_URL_FRAGMENT not in page.url:
        raise RuntimeError(f"wrong prefill destination: {page.url}")
    await log_navigation_state(
        page,
        step="verify_prefill_page",
        attempt=attempt,
        expected=PREFILL_URL_FRAGMENT,
    )
    await wait_for_visible(page.get_by_text("Download Prefilled Data"), "Download Prefilled Data page")
    await wait_for_visible(_prefill_download_button(page), "prefill download button")


async def _recover_to_dashboard(page) -> None:
    logger.info("Income Tax prefill recovery: returning to e-filing dashboard from {}", page.url)
    await page.goto(PREFILL_DASHBOARD_URL, wait_until="commit")
    await page.wait_for_load_state("domcontentloaded", timeout=15_000)


def _prefill_download_button(page):
    return page.get_by_role("button", name=re.compile(r"^Download$", re.IGNORECASE)).first


def _prefill_menu_item(page):
    return income_tax_returns_submenu_item(page, PREFILL_MENU_RE)


async def _select_assessment_year(page, assessment_year: str) -> None:
    current_label = page.get_by_role("combobox").filter(has_text=assessment_year)
    if await current_label.count():
        return

    combo = _prefill_year_combo(page)
    await click_when_ready(page, combo, "prefill assessment year selector", flaky=True)
    option = page.get_by_role("option", name=f"{assessment_year} (Current A.Y.)")
    if not await option.count():
        option = page.get_by_role("option", name=assessment_year)
    await wait_for_visible(option, "prefill assessment year option")
    await click_when_ready(page, option, "prefill assessment year option", flaky=True)
    logger.info("Income Tax portal select: prefill assessment year = {}", assessment_year)
    await wait_for_visible(page.get_by_role("button", name="Download"), "prefill download button")


def _prefill_year_combo(page):
    return page.locator("mat-select[name='year'][role='combobox'], mat-select[name='year']").first
