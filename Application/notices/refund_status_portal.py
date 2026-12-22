from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from Application.notices.notice_portal_list import go_to_next_notice_page

MAX_REFUND_PORTAL_PAGES = 100
REFUND_STATUS_URL_FRAGMENT = "/services/auth/trackstatus"


def _text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


@dataclass
class RefundStatusScan:
    rows: list[dict[str, str]] = field(default_factory=list)
    pages_scanned: int = 0


async def navigate_to_refund_status(page: Any, *, timeout_ms: int = 10_000) -> None:
    if REFUND_STATUS_URL_FRAGMENT in str(page.url or "").lower():
        return
    await page.get_by_role("button", name="Services", exact=True).click(timeout=timeout_ms)
    await asyncio.sleep(0.4)
    await page.get_by_role("link", name="Refunds", exact=True).click(timeout=timeout_ms)
    await page.wait_for_load_state("networkidle")
    await page.get_by_role("link", name="Track Application Status", exact=True).click(timeout=timeout_ms)
    await page.wait_for_load_state("networkidle")
    if REFUND_STATUS_URL_FRAGMENT not in str(page.url or "").lower():
        raise RuntimeError("The GST refund-status page could not be opened.")


async def available_filing_years(page: Any) -> list[str]:
    await navigate_to_refund_status(page)
    await page.locator("#modtype").select_option(label="Refunds")
    await page.get_by_role("radio").first.check()
    try:
        await page.wait_for_function(
            """() => Array.from(document.querySelectorAll('select[name=fin] option'))
              .some(option => /^\\d{4}-\\d{2}$/.test((option.textContent || '').trim()))""",
            timeout=10_000,
        )
    except Exception as exc:
        raise RuntimeError("The GST refund-status filing years did not load.") from exc
    values = await page.locator('select[name="fin"] option').evaluate_all(
        "options => options.map(option => (option.textContent || '').trim()).filter(value => /^\\d{4}-\\d{2}$/.test(value))"
    )
    return [str(value) for value in values]


async def _search_year(page: Any, filing_year: str) -> None:
    await page.locator("#modtype").select_option(label="Refunds")
    await page.get_by_role("radio").first.check()
    await page.locator('select[name="fin"]').select_option(label=filing_year)
    await page.get_by_role("button", name="SEARCH", exact=True).click()
    await page.wait_for_load_state("networkidle")
    try:
        await page.wait_for_function(
            """() => /no records exists for given filing year/i.test(document.body.innerText || '') ||
              Array.from(document.querySelectorAll('table')).some(table =>
                /refund amount claimed/i.test((table.querySelector('thead')?.textContent || '').replace(/\\s+/g, ' ')) &&
                table.querySelectorAll('tbody tr').length > 0)""",
            timeout=15_000,
        )
    except Exception as exc:
        raise RuntimeError(f"GST refund-status results did not load for {filing_year}.") from exc


async def _extract(page: Any) -> list[dict[str, str]]:
    # The portal can retain richer response data in browser memory. Only the
    # eight visible table columns are mapped and persisted by this workflow.
    result = await page.locator("table").evaluate_all(
        """tables => {
          const clean = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const table = tables.find(candidate => /refund amount claimed/i.test(clean(candidate.querySelector('thead')?.textContent)));
          if (!table) return [];
          const headers = Array.from(table.querySelectorAll('thead th')).map(cell => clean(cell.textContent).toLowerCase());
          const wanted = ['gstin', 'arn', 'arn date', 'category', 'tax period', 'jurisdiction information', 'refund amount claimed', 'action/status'];
          const indexes = wanted.map(name => headers.findIndex(header => header === name));
          if (indexes.some(index => index < 0)) throw new Error('Refund status table columns could not be recognized.');
          return Array.from(table.querySelectorAll('tbody tr')).map(row => Array.from(row.children).map(cell => clean(cell.textContent))).filter(cells => cells.length > 7).map(cells => ({
            gstin: cells[indexes[0]], arn: cells[indexes[1]], arn_date: cells[indexes[2]], category: cells[indexes[3]],
            tax_period: cells[indexes[4]], jurisdiction_information: cells[indexes[5]], refund_amount_claimed: cells[indexes[6]], action_status: cells[indexes[7]],
          }));
        }"""
    )
    return [{key: _text(value) for key, value in row.items()} for row in result]


async def scan_refund_status(page: Any, filing_year: str, *, progress: Callable[[str], None] | None = None, checkpoint: Callable[[], Any] | None = None) -> RefundStatusScan:
    # Stay on the same screen between years. Reloading resets the GST Angular
    # paginator without detouring through portal menus or carrying one year's
    # cursor and total into the next year's search.
    if REFUND_STATUS_URL_FRAGMENT in str(page.url or "").lower():
        await page.reload(wait_until="networkidle")
    else:
        await navigate_to_refund_status(page)
    await _search_year(page, filing_year)
    output, signatures = RefundStatusScan(), set()
    for page_number in range(1, MAX_REFUND_PORTAL_PAGES + 1):
        if checkpoint:
            await checkpoint()
        if progress:
            progress(f"Checking refund status for {filing_year}, page {page_number}")
        rows = await _extract(page)
        signature = tuple(row["arn"].casefold() for row in rows)
        if signature in signatures:
            raise RuntimeError("GST refund-status pagination repeated a page.")
        signatures.add(signature)
        output.rows.extend(rows)
        output.pages_scanned = page_number
        if not await go_to_next_notice_page(page):
            return output
    raise RuntimeError("GST refund-status results exceeded the 100-page safety limit.")
