from __future__ import annotations

from dataclasses import dataclass
import re
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from loguru import logger
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from Incometax.download_helpers import portal_download_folder, save_download
from Incometax.efile_menu import (
    click_income_tax_returns_submenu_item,
    income_tax_returns_submenu_item,
    responsive_efiling_ready,
)
from Incometax.errors import IncomeTaxPartialDownloadError, full_exception_detail
from Incometax.models import IncomeTaxDownloadedFile
from Incometax.portal_helpers import (
    AIS_HOST,
    bounded_navigation_backoff,
    click_when_ready,
    ensure_efiling_ready,
    first_page_by_host,
    log_navigation_state,
    wait_for_portal_idle,
    wait_for_visible,
)
from Incometax.selector_diagnostics import click_first_available, describe_open_pages

if TYPE_CHECKING:
    from Incometax.basic_data import BasicDataDownloadContext

AIS_MENU_ITEM_RE = re.compile(r"View\s+Annual\s+Information\s+Statement", re.IGNORECASE)
AIS_OPEN_TIMEOUT_MS = 20_000
AIS_OPEN_ATTEMPTS = 2
AIS_VERIFY_URL_TIMEOUT_MS = 25_000
AIS_MODAL_OPEN_ATTEMPTS = 3
AIS_FILE_DOWNLOAD_ATTEMPTS = 3
AIS_BUTTON_WAIT_MS = 45_000
AIS_ACTIVITY_HISTORY_PATH = "/complianceportal/ais/activity-history"
AIS_ACTIVITY_HISTORY_URL = f"https://ais.insight.gov.in{AIS_ACTIVITY_HISTORY_PATH}"
AIS_INSTRUCTIONS_URL = "https://ais.insight.gov.in/complianceportal/ais/instructions"
AIS_NETWORK_ISSUE_RE = re.compile(
    r"network\s+issue\s+currently|navigate\s+to\s+AIS\s+again|try\s+again\s+after\s+some\s+time",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AISActivityHistoryRow:
    date: str
    activity: str
    description: str
    reference_id: str
    has_download_control: bool


class AISNetworkIssueError(RuntimeError):
    pass


async def download_ais_tis(ctx: "BasicDataDownloadContext") -> list[IncomeTaxDownloadedFile]:
    logger.info("Income Tax AIS/TIS: start for AY {}", ctx.assessment_year)
    ais_page = await open_ais_tab_or_page(ctx)
    files = await run_ais_tis_download_on_verified_page(ctx, ais_page)
    logger.info("Income Tax AIS/TIS: completed with {} file(s)", len(files))
    return files


async def open_ais_tab_or_page(ctx: "BasicDataDownloadContext") -> Page:
    ok, message = await ensure_efiling_ready(ctx.page)
    if not ok:
        if not await responsive_efiling_ready(ctx.page, ctx.pan):
            raise RuntimeError(message)
        logger.info("Income Tax AIS/TIS: e-Filing dashboard confirmed via responsive menu and PAN")

    return await _open_ais_portal(ctx)


async def run_ais_tis_download_on_verified_page(
    ctx: "BasicDataDownloadContext",
    ais_page: Page,
) -> list[IncomeTaxDownloadedFile]:
    await _open_download_modal(ais_page)
    folder = ctx.folder_for("AIS_TIS")
    files: list[IncomeTaxDownloadedFile] = []
    failures: list[str] = []

    for label, document_name, kind in (
        ("AIS PDF", "Annual Information Statement (AIS) - PDF", "ais_pdf"),
        ("TIS PDF", "Taxpayer Information Summary (TIS) - PDF", "tis_pdf"),
    ):
        downloaded = None
        for attempt in range(1, AIS_FILE_DOWNLOAD_ATTEMPTS + 1):
            try:
                async with portal_download_folder(ais_page, folder):
                    downloaded = await _download_modal_file(
                        ais_page, document_name=document_name, folder=folder, kind=kind,
                    )
                break
            except Exception as exc:
                logger.warning(
                    "Income Tax AIS/TIS: {} attempt {}/{} failed: {}",
                    label, attempt, AIS_FILE_DOWNLOAD_ATTEMPTS, full_exception_detail(exc),
                )
        if downloaded is None:
            failures.append(label)
            continue
        files.append(downloaded)
        logger.info("Income Tax AIS/TIS: {} downloaded", label)

    if failures:
        raise IncomeTaxPartialDownloadError(
            f"{', '.join(failures)} did not download after retrying; the other AIS/TIS files were preserved.",
            files,
        )

    return files


async def read_ais_activity_history(ctx: "BasicDataDownloadContext") -> list[AISActivityHistoryRow]:
    ais_page = await _open_ais_portal(ctx)
    await _open_activity_history(ais_page)
    return await _read_activity_history_rows(ais_page)


async def download_ais_activity_history_file(
    ctx: "BasicDataDownloadContext",
    *,
    folder: Path,
    document: Literal["AIS", "TIS"],
    financial_year: str,
    reference_id: str | None = None,
    kind: str | None = None,
) -> IncomeTaxDownloadedFile | None:
    """Download a large-request AIS/TIS file when Activity History exposes it.

    Normal current-year AIS/TIS PDF downloads are only audit rows in Activity
    History; their download column is present but empty. Large generated files
    can surface a row-level download control, so this helper first matches the
    row by reference ID, then falls back to latest FY + document row.
    """
    ais_page = await _open_ais_portal(ctx)
    await _open_activity_history(ais_page)
    row = await _activity_history_row_locator(
        ais_page,
        document=document,
        financial_year=financial_year,
        reference_id=reference_id,
    )
    if row is None:
        return None

    button = await _activity_history_download_control(row)
    if button is None:
        return None

    async with portal_download_folder(ais_page, folder):
        async with ais_page.expect_download(timeout=90_000) as pending:
            await click_when_ready(
                ais_page, button, f"{document} Activity History download", timeout_ms=10_000, flaky=True,
            )
        return await save_download(await pending.value, folder, kind or f"{document.lower()}_activity_history")


async def _open_ais_portal(ctx: "BasicDataDownloadContext"):
    ais_page = await _verified_existing_ais_page(ctx)
    if ais_page is not None:
        return ais_page

    await _close_dashboard_overlay(ctx.page)
    last_reason = ""
    for attempt in range(1, AIS_OPEN_ATTEMPTS + 1):
        try:
            await ctx.page.bring_to_front()
            ais_page = await _open_ais_from_efile_menu(ctx, attempt=attempt)
            verified = await _verify_ais_page(ais_page)
            if verified:
                return verified
            last_reason = f"unexpected AIS page URL: {getattr(ais_page, 'url', '')}"
            await _close_child_page(ais_page, ctx.page)
        except AISNetworkIssueError:
            await _close_child_page(locals().get("ais_page"), ctx.page)
            raise
        except Exception as exc:
            last_reason = str(exc) or type(exc).__name__
            logger.warning("Income Tax AIS/TIS open attempt {} failed: {}", attempt, last_reason)
        if attempt < AIS_OPEN_ATTEMPTS:
            await bounded_navigation_backoff(ctx.page, attempt, reason="AIS wrong destination")
    raise RuntimeError(f"Income Tax portal did not open AIS from the e-File menu: {last_reason}")


async def _open_ais_from_efile_menu(ctx: "BasicDataDownloadContext", *, attempt: int):
    return await _click_and_capture_ais_page(ctx, "View Annual Information Statement menu item", attempt=attempt)


async def _click_and_capture_ais_page(ctx: "BasicDataDownloadContext", description: str, *, attempt: int):
    before_pages = set(ctx.browser_context.pages)
    page_promise = ctx.browser_context.wait_for_event("page", timeout=AIS_OPEN_TIMEOUT_MS)
    await click_income_tax_returns_submenu_item(ctx.page, AIS_MENU_ITEM_RE, description)
    try:
        ais_page = await page_promise
    except PlaywrightTimeoutError:
        ais_page = next((page for page in ctx.browser_context.pages if page not in before_pages), None)
        if ais_page is None:
            ais_page = await first_page_by_host(ctx.browser_context, AIS_HOST)
        if ais_page is None:
            open_pages = await describe_open_pages(ctx.browser_context)
            logger.warning("AIS menu click did not open an AIS tab after '{}'. Open tabs: {}", description, open_pages)
            raise RuntimeError(f"AIS menu click did not open an AIS tab. Open tabs: {open_pages}")
    await log_navigation_state(
        ais_page,
        step="open_ais_child_tab",
        attempt=attempt,
        expected=AIS_HOST,
        reason="captured child tab",
    )
    return ais_page


async def _close_dashboard_overlay(page: Page) -> None:
    await page.keyboard.press("Escape")
    await page.wait_for_timeout(300)


def _ais_menu_item(page: Page):
    return income_tax_returns_submenu_item(page, AIS_MENU_ITEM_RE)


async def _verified_existing_ais_page(ctx: "BasicDataDownloadContext"):
    candidate = await first_page_by_host(ctx.browser_context, AIS_HOST)
    if candidate is None:
        return None
    return await _verify_ais_page(candidate)


async def _verify_ais_page(page: Page | None):
    if page is None or page.is_closed():
        return None
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=10_000)
    except Exception:
        pass
    await _raise_if_ais_network_issue(page)
    try:
        await page.wait_for_url(re.compile(r"ais\.insight\.gov\.in"), timeout=AIS_VERIFY_URL_TIMEOUT_MS)
    except Exception:
        await log_navigation_state(
            page,
            step="verify_ais_child_tab",
            attempt=1,
            expected=AIS_HOST,
            reason="wrong destination",
            level="warning",
        )
        return None
    if AIS_HOST not in page.url:
        return None
    return page


async def _close_child_page(child_page: Page | None, parent_page: Page) -> None:
    if child_page is None or child_page == parent_page or child_page.is_closed():
        return
    try:
        await child_page.close()
    except Exception:
        pass
    try:
        await parent_page.bring_to_front()
    except Exception:
        pass


async def _open_activity_history(page: Page) -> None:
    if AIS_ACTIVITY_HISTORY_PATH in page.url:
        await wait_for_visible(page.get_by_role("heading", name=re.compile(r"Activity\s+History", re.IGNORECASE)), "AIS Activity History")
        return

    selectors = [
        page.get_by_role("link", name=re.compile(r"Activity\s+History", re.IGNORECASE)),
        page.locator("a:has-text('Activity History')"),
        page.locator("xpath=//a[contains(normalize-space(.), 'Activity History')]"),
    ]
    try:
        await click_first_available(page, selectors, "AIS Activity History link")
    except Exception:
        await page.goto(AIS_ACTIVITY_HISTORY_URL, wait_until="commit")
    await wait_for_visible(page.get_by_role("heading", name=re.compile(r"Activity\s+History", re.IGNORECASE)), "AIS Activity History")
    await wait_for_visible(page.locator("table.mat-table"), "AIS Activity History table")


async def _read_activity_history_rows(page: Page) -> list[AISActivityHistoryRow]:
    rows = await page.evaluate(
        """
        () => Array.from(document.querySelectorAll('tr.mat-row')).map((row) => {
            const cellText = (selector) => {
                const el = row.querySelector(selector);
                return el ? el.innerText.replace(/\\s+/g, ' ').trim() : '';
            };
            const downloadCell = row.querySelector('td.mat-column-download');
            const hasDownloadControl = !!downloadCell && !!downloadCell.querySelector(
                'button:not([disabled]), a, input:not([disabled]), [role="button"]:not([aria-disabled="true"]), img'
            );
            return {
                date: cellText('td.mat-column-date, td.cdk-column-date'),
                activity: cellText('td.mat-column-activityType, td.cdk-column-activityType'),
                description: cellText('td.mat-column-description, td.cdk-column-description'),
                reference_id: cellText('td.mat-column-referenceId, td.cdk-column-referenceId'),
                has_download_control: hasDownloadControl,
            };
        }).filter((row) => row.date || row.activity || row.description || row.reference_id)
        """
    )
    return [AISActivityHistoryRow(**row) for row in rows]


async def _activity_history_row_locator(
    page: Page,
    *,
    document: Literal["AIS", "TIS"],
    financial_year: str,
    reference_id: str | None,
):
    rows = page.locator("tr.mat-row")
    if reference_id:
        exact = rows.filter(has_text=reference_id).first
        if await exact.count():
            return exact

    doc_pattern = rf"{re.escape(document)}\s+-\s+F\.Y\.\s+{re.escape(financial_year)}"
    matching = rows.filter(has_text=re.compile(document, re.IGNORECASE)).filter(
        has_text=re.compile(doc_pattern, re.IGNORECASE)
    )
    if await matching.count():
        return matching.first
    return None


async def _activity_history_download_control(row):
    download_cell = row.locator("td.mat-column-download, td.cdk-column-download").first
    if not await download_cell.count():
        return None

    selectors = [
        download_cell.get_by_role("button", name=re.compile(r"download", re.IGNORECASE)),
        download_cell.get_by_text(re.compile(r"download", re.IGNORECASE)),
        download_cell.locator("button:not([disabled])"),
        download_cell.locator("a"),
        download_cell.locator("input:not([disabled])"),
        download_cell.locator("[role='button']:not([aria-disabled='true'])"),
        download_cell.locator("img"),
    ]
    for locator in selectors:
        target = locator.first
        try:
            if await target.count() and await target.is_visible() and await target.is_enabled():
                return target
        except Exception:
            continue
    return None


async def _open_download_modal(page) -> None:
    last_error: Exception | None = None
    for attempt in range(1, AIS_MODAL_OPEN_ATTEMPTS + 1):
        try:
            await _raise_if_ais_network_issue(page)
            if not page.url.endswith("/instructions"):
                await page.goto(AIS_INSTRUCTIONS_URL, wait_until="commit")
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=10_000)
                await page.wait_for_load_state("networkidle", timeout=8_000)
            except Exception:
                logger.debug("Income Tax AIS/TIS: continuing after best-effort instructions page settle")
            await _raise_if_ais_network_issue(page)
            logger.info("Income Tax AIS/TIS: waiting for Compliance Portal instructions page")
            await wait_for_portal_idle(page, description="AIS instructions page", timeout_ms=AIS_BUTTON_WAIT_MS)
            if await page.get_by_text("Annual Information Statement (AIS) - PDF").count():
                return
            button = page.locator("button:has-text('Download AIS/TIS'), [role='button']:has-text('Download AIS/TIS')").first
            logger.info("Income Tax AIS/TIS: waiting for Download AIS/TIS button")
            target = await wait_for_visible(button, "Download AIS/TIS button", timeout_ms=AIS_BUTTON_WAIT_MS)
            await target.scroll_into_view_if_needed(timeout=5_000)
            await wait_for_portal_idle(page, description="Download AIS/TIS button", timeout_ms=30_000)
            await target.click(timeout=10_000)
            logger.info("Income Tax AIS/TIS: clicked Download AIS/TIS button")
            logger.info("Income Tax AIS/TIS: waiting for AIS/TIS download modal")
            await wait_for_visible(page.get_by_text("Annual Information Statement (AIS) - PDF"), "AIS/TIS download modal", timeout_ms=AIS_BUTTON_WAIT_MS)
            return
        except Exception as exc:
            if isinstance(exc, AISNetworkIssueError):
                raise
            last_error = exc
            logger.warning("Income Tax AIS/TIS modal open attempt {}/{} failed: {}", attempt, AIS_MODAL_OPEN_ATTEMPTS, str(exc) or type(exc).__name__)
            if attempt < AIS_MODAL_OPEN_ATTEMPTS:
                try:
                    await page.goto(AIS_INSTRUCTIONS_URL, wait_until="commit")
                    await page.reload(wait_until="domcontentloaded")
                except Exception:
                    pass
    raise RuntimeError("Income Tax portal did not show Download AIS/TIS button after retrying the AIS instructions page.") from last_error


async def _raise_if_ais_network_issue(page: Page) -> None:
    try:
        if await page.get_by_text(AIS_NETWORK_ISSUE_RE).count() > 0:
            raise AISNetworkIssueError(
                "AIS portal reports a network issue. Skipping AIS/TIS for this run."
            )
    except AISNetworkIssueError:
        raise
    except Exception:
        return


async def _download_modal_file(
    page,
    *,
    document_name: str,
    folder,
    kind: str,
) -> IncomeTaxDownloadedFile | None:
    button = _modal_download_button(page, document_name)
    target = await wait_for_visible(button, f"{kind} download button")
    if await target.is_disabled():
        return None

    logger.info("Income Tax AIS/TIS: clicking {} download", kind)
    await target.scroll_into_view_if_needed(timeout=5_000)
    async with page.expect_download(timeout=90_000) as pending:
        await target.click(timeout=10_000)
    return await save_download(await pending.value, folder, kind)


def _modal_download_button(page: Page, document_name: str):
    row = page.locator(".download-popup-container .containet-margin").filter(
        has_text=re.compile(rf"^{re.escape(document_name)}", re.IGNORECASE)
    )
    button = row.get_by_role("button", name=re.compile(r"^Download$", re.IGNORECASE))
    return button.first
