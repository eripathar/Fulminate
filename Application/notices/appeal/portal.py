from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Literal

from Application.notices.notice_portal_list import (
    PORTAL_CONTROL_TIMEOUT_MS,
    PortalControlUnavailable,
    check_with_homepage_recovery,
    go_to_next_notice_page,
)

ApplicationType = Literal["appeal", "drc03"]
MAX_APPLICATION_PORTAL_PAGES = 100
_LABELS = {"appeal": "Appeal to Appellate Authority", "drc03": "Intimation of Voluntary Payment - DRC-03"}
_VALUES = {"appeal": "APPEL", "drc03": "ADJVP"}
MY_APPLICATIONS_URL_FRAGMENT = "/litserv/auth/case/search"


def _text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


@dataclass
class ApplicationScan:
    rows: list[dict] = field(default_factory=list)
    pages_scanned: int = 0
    no_records: bool = False


async def navigate_to_my_applications(page, *, timeout_ms: int = PORTAL_CONTROL_TIMEOUT_MS) -> None:
    # A multi-month scan remains on this page after each Search. Reopening the
    # Services menu in that state is unnecessary and risks interacting with a
    # header control while the form results are being refreshed.
    if MY_APPLICATIONS_URL_FRAGMENT in str(page.url or "").lower():
        return
    await page.get_by_role("button", name="Services", exact=True).or_(
        page.locator('a.dropdown-toggle:has-text("Services"), button:has-text("Services")')
    ).filter(visible=True).first.click(timeout=timeout_ms)
    await asyncio.sleep(0.5)
    # Breadcrumbs can repeat this label; only the dropdown is a menu control.
    await page.locator("a.dropdown-toggle").filter(
        has_text=re.compile(r"^\s*User Services\s*$")
    ).click(timeout=timeout_ms)
    await page.wait_for_load_state("networkidle")
    await page.get_by_role("link", name="My Applications", exact=True).or_(
        page.locator('a:has-text("My Applications")')
    ).filter(visible=True).first.click(timeout=timeout_ms)
    await page.wait_for_load_state("networkidle")
    if MY_APPLICATIONS_URL_FRAGMENT not in str(page.url or "").lower():
        raise PortalControlUnavailable("The GST My Applications page could not be opened.")


async def _inject_date(page, selector: str, value: str) -> None:
    await page.locator(selector).first.evaluate(
        """(element, value) => {
          element.removeAttribute('readonly'); element.value = value;
          element.dispatchEvent(new Event('input', { bubbles: true }));
          element.dispatchEvent(new Event('change', { bubbles: true }));
          element.dispatchEvent(new Event('blur', { bubbles: true }));
        }""",
        value,
        timeout=PORTAL_CONTROL_TIMEOUT_MS,
    )


async def _query(page, app_type: ApplicationType, start: date, end: date) -> None:
    select = page.locator("#up_type")
    await select.locator(f'option[value="{_VALUES[app_type]}"]').wait_for(state="attached", timeout=PORTAL_CONTROL_TIMEOUT_MS)
    await select.select_option(value=_VALUES[app_type], timeout=PORTAL_CONTROL_TIMEOUT_MS)
    await _inject_date(page, 'input[name="fromdate"]', start.strftime("%d/%m/%Y"))
    await _inject_date(page, 'input[name="todate"]', end.strftime("%d/%m/%Y"))
    values = await page.evaluate("""() => ({
      from: document.querySelector('input[name=fromdate]')?.value || '', to: document.querySelector('input[name=todate]')?.value || '',
      type: document.querySelector('#up_type')?.selectedOptions?.[0]?.textContent || ''
    })""")
    if _text(values.get("from")) != start.strftime("%d/%m/%Y") or _text(values.get("to")) != end.strftime("%d/%m/%Y") or _text(values.get("type")) != _LABELS[app_type]:
        raise RuntimeError("GST My Applications did not retain the requested application type and date range.")
    # Do not use a broad `search` name here: the portal header also exposes a
    # "Search Taxpayer" button, which can be the first accessible match after
    # the date fields are changed.
    form = page.locator("form").filter(has=page.locator('input[name="fromdate"]')).first
    search = form.get_by_role("button", name=re.compile(r"^search$", re.I))
    if await search.count() == 0:
        search = form.locator(
            'input[type="submit"][value="SEARCH"], '
            'input[type="button"][value="SEARCH"], '
            'button[id="search"]'
        ).first
    if await search.count() == 0:
        # Some portal releases omit the form element while keeping the filter
        # fields. Restrict the fallback to an exact Search label and never to
        # a navigation control such as Search Taxpayer.
        search = page.get_by_role("button", name=re.compile(r"^search$", re.I)).first
    await search.click(timeout=PORTAL_CONTROL_TIMEOUT_MS)
    await page.wait_for_load_state("networkidle")


async def _extract(page) -> tuple[list[dict], bool, bool]:
    result = await page.evaluate(r"""() => {
      const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
      const table = Array.from(document.querySelectorAll('table')).find((item) => /arn\s*\/?\s*rfn/i.test(clean(item.querySelector('thead')?.textContent)));
      const pageText = clean(document.body.textContent);
      if (!table) return { rows: [], noRecords: /no records found/i.test(pageText), valid: false };
      const headers = Array.from(table.querySelectorAll('thead th')).map((item) => clean(item.textContent).toLowerCase().replace(/[^a-z0-9]/g, ''));
      const wanted = [/^arnrfn$/, /^formno$/, /^formdescription$/, /^dateoffiling$/, /^status$/];
      const indexes = wanted.map((pattern) => headers.findIndex((header) => pattern.test(header)));
      if (indexes.some((index) => index < 0)) return { rows: [], noRecords: false, valid: false };
      const rows = Array.from(table.querySelectorAll('tbody tr')).map((tr) => Array.from(tr.children).map((cell) => clean(cell.textContent)))
        .filter((cells) => cells.length > Math.max(...indexes) && !/no records found/i.test(cells.join(' ')))
        .map((cells) => ({ arn_rfn: cells[indexes[0]], form_no: cells[indexes[1]], description: cells[indexes[2]], filing_date: cells[indexes[3]], portal_status: cells[indexes[4]] }));
      return { rows, noRecords: false, valid: true };
    }""")
    return [dict(item) for item in result.get("rows", [])], bool(result.get("noRecords")), bool(result.get("valid"))


async def scan_my_applications(page, app_type: ApplicationType, start: date, end: date, *, progress: Callable[[str], None] | None = None, checkpoint=None) -> ApplicationScan:
    await navigate_to_my_applications(page)
    await _query(page, app_type, start, end)
    output = ApplicationScan()
    signatures: set[tuple[str, ...]] = set()
    for page_number in range(1, MAX_APPLICATION_PORTAL_PAGES + 1):
        if checkpoint:
            await checkpoint()
        if progress:
            progress(f"Scanning {app_type} results page {page_number}")
        rows, no_records, valid = await _extract(page)
        if no_records:
            if page_number != 1:
                raise RuntimeError("GST My Applications pagination became inconsistent.")
            output.no_records = True
            output.pages_scanned = 1
            return output
        if not valid:
            raise RuntimeError("The GST My Applications results table could not be recognized.")
        signature = tuple(_text(row.get("arn_rfn")).casefold() for row in rows)
        if signature in signatures:
            raise RuntimeError("GST My Applications pagination repeated a page.")
        signatures.add(signature)
        output.rows.extend(rows)
        output.pages_scanned = page_number
        if page_number == MAX_APPLICATION_PORTAL_PAGES:
            # The shared paginator returns False for a disabled/absent next control.
            if await go_to_next_notice_page(page):
                raise RuntimeError("GST My Applications exceeded the 100-page safety limit.")
            return output
        if not await go_to_next_notice_page(page):
            return output
    return output


async def check_my_applications(downloader, expected_gstin, app_type: ApplicationType, start: date, end: date, *, progress=None, checkpoint=None) -> ApplicationScan:
    async def report_recovery(message: str) -> None:
        if progress:
            progress(message)

    return await check_with_homepage_recovery(
        downloader, expected_gstin,
        lambda page: scan_my_applications(page, app_type, start, end, progress=progress, checkpoint=checkpoint),
        progress=report_recovery, checkpoint=checkpoint,
    )
