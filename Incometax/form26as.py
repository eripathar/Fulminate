from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from Incometax.download_helpers import portal_download_folder, save_download
from Incometax.form26as_postprocess import schedule_26as_excel as _schedule_26as_excel
from Incometax.efile_menu import (
    click_income_tax_returns_submenu_item,
    income_tax_returns_submenu_item,
    open_efile_income_tax_returns_menu,
    responsive_efiling_ready,
)
from Incometax.models import IncomeTaxDownloadedFile
from Incometax.portal_helpers import (
    TRACES_HOST,
    bounded_navigation_backoff,
    click_when_ready,
    ensure_efiling_ready,
    first_page_by_host,
    log_navigation_state,
    wait_for_visible,
)
from Incometax.selector_diagnostics import click_first_visible_enabled

if TYPE_CHECKING:
    from Incometax.basic_data import BasicDataDownloadContext

TRACES_WELCOME_URL_FRAGMENT = "/welcome26AS.xhtml"
TRACES_VIEW_URL_FRAGMENT = "/view26AS.xhtml"
TRACES_ERROR_URL_FRAGMENT = "/en/maint/err_systm.html"
FORM_26AS_MENU_RE = re.compile(r"View\s+Form\s+26AS", re.IGNORECASE)
TRACES_TECHNICAL_ERROR_RE = re.compile(
    r"System\s+has\s+encountered\s+a\s+technical\s+problem\.\s+Please\s+try\s+after\s+some\s+time",
    re.IGNORECASE,
)
TRACES_MAINTENANCE_RE = re.compile(
    r"Website\s+down\s+under\s+maintenance|planned\s+maintenance|under\s+maintenance",
    re.IGNORECASE,
)
TRACES_OPEN_ATTEMPTS = 3
TRACES_STEP_ATTEMPTS = 3
TRACES_STEP_WAIT_MS = 2_000
TRACES_DOWNLOAD_ATTEMPTS = 3
TRACES_DOWNLOAD_WAIT_MS = 30_000


class TracesTechnicalError(RuntimeError):
    pass


class TracesMaintenanceError(RuntimeError):
    pass


async def download_26as(ctx: "BasicDataDownloadContext") -> list[IncomeTaxDownloadedFile]:
    logger.info("Income Tax 26AS: start for AY {}", ctx.assessment_year)
    traces_page = await open_26as_tab_or_page(ctx)
    files = await run_26as_download_on_verified_page(ctx, traces_page)
    logger.info("Income Tax 26AS: completed")
    return files


async def open_26as_tab_or_page(ctx: "BasicDataDownloadContext") -> Page:
    ok, message = await ensure_efiling_ready(ctx.page)
    if not ok:
        if not await responsive_efiling_ready(ctx.page, ctx.pan):
            raise RuntimeError(message)
        logger.info("Income Tax 26AS: e-Filing dashboard confirmed via responsive menu and PAN")

    return await _open_prepared_traces_26as(ctx)


async def run_26as_download_on_verified_page(
    ctx: "BasicDataDownloadContext",
    traces_page: Page,
) -> list[IncomeTaxDownloadedFile]:
    await _prepare_26as_view(traces_page)
    folder = ctx.folder_for("26AS")

    await _select_assessment_year(traces_page, ctx.assessment_year)
    await _select_26as_view_type(traces_page, "HTML")
    logger.info("Income Tax 26AS: opening HTML view")
    await _click_view_26as_html(traces_page)
    await _wait_for_pdf_export_button(traces_page)
    pdf_file = await _click_download_with_fallback(
        traces_page, _pdf_export_button_selectors(traces_page), "26AS PDF export button", folder, "26as_pdf",
    )
    _schedule_26as_excel(ctx, pdf_file)

    await _select_assessment_year(traces_page, ctx.assessment_year)
    await _select_26as_view_type(traces_page, "Text")
    logger.info("Income Tax 26AS: downloading text")
    text_file = await _click_download_with_fallback(
        traces_page, _view_download_button_selectors(traces_page), "26AS text download button", folder, "26as_text",
    )
    return [pdf_file, text_file]

async def _open_prepared_traces_26as(ctx: "BasicDataDownloadContext"):
    last_error: Exception | None = None
    for attempt in range(1, TRACES_OPEN_ATTEMPTS + 1):
        ok, message = await ensure_efiling_ready(ctx.page)
        if not ok:
            if not await responsive_efiling_ready(ctx.page, ctx.pan):
                raise RuntimeError(message)
            logger.info("Income Tax 26AS: e-Filing dashboard confirmed via responsive menu and PAN")
        await _continue_efiling_session_if_prompted(ctx.page)

        traces_page = await _open_traces_26as(ctx)
        try:
            await _raise_if_traces_unavailable(traces_page)
            await _prepare_26as_view(traces_page)
            await _raise_if_traces_unavailable(traces_page)
            return traces_page
        except TracesMaintenanceError:
            raise
        except TracesTechnicalError as exc:
            last_error = exc
            await _close_traces_page(traces_page, ctx.page)
            await ctx.page.bring_to_front()
        except Exception as exc:
            last_error = exc
            await _close_traces_page(traces_page, ctx.page)
            await ctx.page.bring_to_front()
        if attempt < TRACES_OPEN_ATTEMPTS:
            await bounded_navigation_backoff(ctx.page, attempt, reason="TRACES open retry")
    raise RuntimeError("TRACES could not open Form 26AS because the portal reported a technical problem.") from last_error


async def _open_traces_26as(ctx: "BasicDataDownloadContext"):
    traces_page = await first_page_by_host(ctx.browser_context, TRACES_HOST)
    if traces_page is not None:
        if await _is_verified_traces_26as_page(traces_page):
            return traces_page
        else:
            await _close_traces_page(traces_page, ctx.page)

    before_pages = set(ctx.browser_context.pages)
    page_promise = ctx.browser_context.wait_for_event("page", timeout=20_000)
    await _click_26as_menu_item(ctx.page)
    try:
        traces_page = await page_promise
    except PlaywrightTimeoutError:
        traces_page = next((page for page in ctx.browser_context.pages if page not in before_pages), None)
    if traces_page is None:
        traces_page = await first_page_by_host(ctx.browser_context, TRACES_HOST)
        if traces_page is None:
            raise RuntimeError("Income Tax portal did not open a TRACES 26AS tab.")
    await traces_page.wait_for_load_state("domcontentloaded")
    await log_navigation_state(
        traces_page,
        step="open_traces_child_tab",
        attempt=1,
        expected=TRACES_HOST,
        reason="captured child tab",
    )
    await _raise_if_traces_maintenance(traces_page)
    if not await _is_verified_traces_26as_page(traces_page):
        await log_navigation_state(
            traces_page,
            step="verify_traces_child_tab",
            attempt=1,
            expected=f"{TRACES_HOST} {TRACES_WELCOME_URL_FRAGMENT} or {TRACES_VIEW_URL_FRAGMENT}",
            reason="wrong or stale TRACES tab",
            level="warning",
        )
        raise RuntimeError(f"TRACES opened an unexpected page: {traces_page.url}")
    return traces_page


async def _open_income_tax_returns_menu_with_fallback(page: Page) -> None:
    await open_efile_income_tax_returns_menu(page)


async def _click_26as_menu_item(page: Page) -> None:
    await click_income_tax_returns_submenu_item(page, FORM_26AS_MENU_RE, "View Form 26AS menu item")


def _form_26as_menu_item(page: Page):
    return income_tax_returns_submenu_item(page, FORM_26AS_MENU_RE)


async def _prepare_26as_view(page: Page) -> None:
    if "Page Expiry" in await page.title():
        raise RuntimeError("TRACES 26AS page expired. Reopen 26AS from the e-filing menu and retry.")

    await _raise_if_traces_unavailable(page)
    if TRACES_WELCOME_URL_FRAGMENT in page.url:
        await _accept_traces_welcome(page)

    await wait_for_visible(page.locator("#AssessmentYearDropDown"), "26AS assessment year selector")


async def _is_verified_traces_26as_page(page: Page) -> bool:
    if page.is_closed() or TRACES_HOST not in page.url:
        return False
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=10_000)
    except Exception:
        pass
    if await _is_traces_maintenance(page) or await _is_traces_technical_error(page):
        return False
    try:
        if "Page Expiry" in await page.title():
            return False
    except Exception:
        return False
    if TRACES_WELCOME_URL_FRAGMENT in page.url:
        return True
    if TRACES_VIEW_URL_FRAGMENT in page.url:
        try:
            await page.locator("#AssessmentYearDropDown").first.wait_for(state="visible", timeout=5_000)
            return True
        except Exception:
            return False
    return False


async def _accept_traces_welcome(page: Page) -> None:
    await _click_traces_checkbox(page)
    await _click_traces_proceed(page)
    await _raise_if_traces_unavailable(page)
    if TRACES_WELCOME_URL_FRAGMENT in page.url:
        await _click_view_tax_credit(page)
    await _raise_if_traces_unavailable(page)


async def _click_traces_checkbox(page: Page) -> None:
    selectors = [
        page.locator("#Details"),
        page.get_by_role("checkbox"),
        page.locator("input[type='checkbox']"),
    ]
    for locator in selectors:
        for _attempt in range(TRACES_STEP_ATTEMPTS):
            target = locator.first
            if await target.count() and await target.is_visible():
                if not await target.is_checked():
                    await click_when_ready(page, target, "TRACES agreement checkbox", timeout_ms=5_000, flaky=True)
                return
            await page.wait_for_timeout(TRACES_STEP_WAIT_MS)
    raise RuntimeError("TRACES did not show the Form 26AS agreement checkbox.")


async def _click_traces_proceed(page: Page) -> None:
    selectors = [
        page.get_by_role("button", name=re.compile(r"^Proceed$", re.IGNORECASE)),
        page.locator("button").filter(has_text=re.compile(r"^Proceed$", re.IGNORECASE)),
        page.locator("input[type='button'][value='Proceed'], input[type='submit'][value='Proceed']"),
    ]
    await _click_first_visible_enabled(page, selectors, "TRACES Proceed button")


async def _click_view_tax_credit(page: Page) -> None:
    selectors = [
        page.get_by_role("link", name=re.compile(r"View\s+Tax\s+Credit", re.IGNORECASE)),
        page.locator("a[href*='view26AS']"),
        page.locator("xpath=//a[contains(normalize-space(.), 'View Tax Credit') or contains(@href, 'view26AS')]"),
    ]
    await _click_first_visible_enabled(page, selectors, "View Tax Credit link")


async def _select_assessment_year(page: Page, assessment_year: str) -> None:
    selectors = [
        page.locator("#AssessmentYearDropDown"),
        page.get_by_role("combobox").filter(has=page.locator("option", has_text=re.compile(r"^\d{4}-\d{2}$"))),
        page.locator("select").filter(has=page.locator("option", has_text=assessment_year)),
    ]
    await _select_first_matching_option(page, selectors, assessment_year, "26AS assessment year selector")


async def _select_26as_view_type(page: Page, view_type: str) -> None:
    selectors = [
        page.locator("#viewType"),
        page.get_by_role("combobox").filter(has=page.locator("option", has_text=re.compile(r"^(HTML|Text)$"))),
        page.locator("select").filter(has=page.locator("option", has_text=view_type)),
    ]
    await _select_first_matching_option(page, selectors, view_type, f"26AS {view_type} view selector")


async def _select_first_matching_option(page: Page, selectors: list, option: str, description: str) -> None:
    last_error: Exception | None = None
    for _attempt in range(TRACES_STEP_ATTEMPTS):
        await _raise_if_traces_unavailable(page)
        for locator in selectors:
            target = locator.first
            if not await target.count() or not await target.is_visible() or not await target.is_enabled():
                continue
            try:
                await target.select_option(option, timeout=5_000)
                logger.info("Income Tax portal select: {} = {}", description, option)
                await page.wait_for_timeout(500)
                return
            except Exception as exc:
                last_error = exc
                try:
                    await target.select_option(label=option, timeout=5_000)
                    logger.info("Income Tax portal select: {} = {}", description, option)
                    await page.wait_for_timeout(500)
                    return
                except Exception as label_exc:
                    last_error = label_exc
        await page.wait_for_timeout(TRACES_STEP_WAIT_MS)
    raise RuntimeError(f"TRACES did not allow selecting {description}.") from last_error


async def _click_view_26as_html(page: Page) -> None:
    await _click_first_visible_enabled(page, _view_download_button_selectors(page), "26AS HTML View / Download button")
    await _raise_if_traces_unavailable(page)


async def _wait_for_pdf_export_button(page: Page) -> None:
    for _attempt in range(TRACES_STEP_ATTEMPTS):
        await _raise_if_traces_unavailable(page)
        for locator in _pdf_export_button_selectors(page):
            target = locator.first
            if await target.count() and await target.is_visible() and await target.is_enabled():
                return
        await page.wait_for_timeout(TRACES_STEP_WAIT_MS)
    raise RuntimeError("TRACES did not enable the 26AS Export as PDF button after HTML view.")


async def _click_download_with_fallback(page: Page, selectors: list, description: str, folder: Path, kind: str):
    last_error: Exception | None = None
    for _attempt in range(TRACES_DOWNLOAD_ATTEMPTS):
        await _raise_if_traces_unavailable(page)
        for locator in selectors:
            target = locator.first
            if not await target.count() or not await target.is_visible() or not await target.is_enabled():
                continue
            async with portal_download_folder(page, folder):
                try:
                    async with page.expect_download(timeout=TRACES_DOWNLOAD_WAIT_MS) as pending:
                        await click_when_ready(page, target, description, timeout_ms=5_000, flaky=True)
                    download = await pending.value
                except Exception as exc:
                    last_error = exc
                    continue
                return await save_download(download, folder, kind)
        await page.wait_for_timeout(TRACES_STEP_WAIT_MS)
    raise RuntimeError(f"TRACES did not complete {description}.") from last_error


def _view_download_button_selectors(page: Page) -> list:
    return [
        page.locator("#btnSubmit"),
        page.locator("input[type='button'][value*='View'], input[type='submit'][value*='View']"),
        page.locator("xpath=//button[contains(normalize-space(.), 'View') and contains(normalize-space(.), 'Download')]"),
    ]


def _pdf_export_button_selectors(page: Page) -> list:
    return [
        page.locator("#pdfBtn"),
        page.get_by_role("button", name=re.compile(r"Export\s+as\s+PDF", re.IGNORECASE)),
        page.locator("input[type='button'][value*='PDF'], input[type='submit'][value*='PDF']"),
        page.locator("xpath=//button[contains(normalize-space(.), 'Export') and contains(normalize-space(.), 'PDF')]"),
    ]


async def _click_first_visible_enabled(page: Page, selectors: list, description: str) -> None:
    await click_first_visible_enabled(
        page,
        selectors,
        description,
        attempts=TRACES_STEP_ATTEMPTS,
        wait_ms=TRACES_STEP_WAIT_MS,
        before_attempt=lambda: _raise_if_traces_unavailable(page),
        wait_domcontentloaded=True,
        failure_message=f"TRACES did not show an enabled {description}.",
    )


async def _continue_efiling_session_if_prompted(page: Page) -> None:
    selectors = [
        page.get_by_role("button", name=re.compile(r"Continue\s+Session", re.IGNORECASE)),
        page.locator("button").filter(has_text=re.compile(r"Continue\s+Session", re.IGNORECASE)),
        page.locator("xpath=//button[contains(normalize-space(.), 'Continue Session')]"),
    ]
    for locator in selectors:
        target = locator.first
        if await target.count() and await target.is_visible() and await target.is_enabled():
            await target.click(timeout=5_000)
            await page.wait_for_load_state("domcontentloaded", timeout=15_000)
            return


async def _raise_if_traces_technical_error(page: Page) -> None:
    if await _is_traces_technical_error(page):
        raise TracesTechnicalError("TRACES reported a technical problem.")


async def _raise_if_traces_maintenance(page: Page) -> None:
    if await _is_traces_maintenance(page):
        raise TracesMaintenanceError(
            "TRACES website is down under maintenance. Skipping 26AS for this run."
        )


async def _raise_if_traces_unavailable(page: Page) -> None:
    await _raise_if_traces_maintenance(page)
    await _raise_if_traces_technical_error(page)


async def _is_traces_maintenance(page: Page) -> bool:
    try:
        if "maintenance" in (await page.title()).lower():
            return True
    except Exception:
        pass
    try:
        return await page.get_by_text(TRACES_MAINTENANCE_RE).count() > 0
    except Exception:
        return False


async def _is_traces_technical_error(page: Page) -> bool:
    if TRACES_ERROR_URL_FRAGMENT in page.url:
        return True
    try:
        return await page.get_by_text(TRACES_TECHNICAL_ERROR_RE).count() > 0
    except Exception:
        return False


async def _close_traces_page(traces_page: Page, fallback_page: Page) -> None:
    if traces_page == fallback_page or traces_page.is_closed():
        return
    await traces_page.close()
