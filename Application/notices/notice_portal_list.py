from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from loguru import logger
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from Application.browser_core.gst_session_identity import verify_active_gst_identity
from Application.browser_core.login_destination import is_gst_home_url
from Application.browser_core.portal_health import hard_reset_portal


NOTICE_DATE_FMT = "%d/%m/%Y"
NOTICE_URL_FRAGMENT = "/services/auth/notices"
MAX_NOTICE_PORTAL_PAGES = 5
PORTAL_CONTROL_TIMEOUT_MS = 30_000
HOMEPAGE_RECOVERY_ATTEMPTS = 2


class PortalControlUnavailable(RuntimeError):
    """A control or destination needed for a portal check could not be reached."""


async def check_with_homepage_recovery(downloader, expected_gstin, check, *, progress=None, checkpoint=None):
    """Restart only the failed portal check, before its results are saved."""
    for attempt in range(HOMEPAGE_RECOVERY_ATTEMPTS + 1):
        if checkpoint:
            await checkpoint()
        try:
            if attempt:
                if progress:
                    await progress(f"Recovering from GST homepage ({attempt}/{HOMEPAGE_RECOVERY_ATTEMPTS})")
                await hard_reset_portal(downloader)
                page = downloader.page
                if is_gst_home_url(page.url):
                    await page.get_by_role("link", name="Login", exact=True).first.click(
                        timeout=PORTAL_CONTROL_TIMEOUT_MS
                    )
                if await downloader.check_login_status():
                    raise PortalControlUnavailable("Logged out for good. Sign in to GST and try again.")
                if checkpoint:
                    await checkpoint()
                await verify_active_gst_identity(downloader, expected_gstin)
            return await check(downloader.page)
        except (PlaywrightTimeoutError, PortalControlUnavailable):
            if attempt == HOMEPAGE_RECOVERY_ATTEMPTS:
                raise


def normalize_ws(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _rows_signature(rows: list[dict]) -> str:
    stable = [
        {
            key: row.get(key, "")
            for key in ("notice_id", "type", "description", "issued_date", "due_date", "actions")
        }
        for row in rows
    ]
    return hashlib.sha256(
        json.dumps(stable, ensure_ascii=True, sort_keys=True).encode("utf-8")
    ).hexdigest()


@dataclass
class NoticeDashboardScan:
    rows: list[dict] = field(default_factory=list)
    pages_scanned: int = 0
    status: str = "complete"
    issue_codes: list[str] = field(default_factory=list)
    portal_page_limit_reached: bool = False


async def navigate_to_notice_dashboard(page, *, timeout_ms: int = 10_000) -> bool:
    if NOTICE_URL_FRAGMENT in str(page.url or "").lower():
        return True
    try:
        await page.get_by_role("button", name="Services", exact=True).or_(
            page.locator('a.dropdown-toggle:has-text("Services"), button:has-text("Services")')
        ).filter(visible=True).first.click(timeout=timeout_ms)
    except Exception:
        return False
    await asyncio.sleep(1)
    try:
        await page.locator("a.dropdown-toggle").filter(
            has_text=re.compile(r"^\s*User Services\s*$"), visible=True
        ).first.click(timeout=timeout_ms)
    except Exception:
        return False
    await page.wait_for_load_state("networkidle")
    try:
        await page.get_by_role("link", name="View Notices and Orders", exact=True).filter(
            visible=True
        ).first.click(timeout=timeout_ms)
    except Exception:
        return False
    await page.wait_for_load_state("networkidle")
    await asyncio.sleep(1)
    return NOTICE_URL_FRAGMENT in str(page.url or "").lower()


async def apply_notice_date_filter(
    page,
    *,
    from_date: date,
    to_date: date,
    progress_callback: Callable[[str], None] | None = None,
) -> None:
    if progress_callback:
        progress_callback("Applying the notice date range")
    for selector, value in (
        ("#fmdt", from_date.strftime(NOTICE_DATE_FMT)),
        ("#todt", to_date.strftime(NOTICE_DATE_FMT)),
    ):
        field = page.locator(selector).first
        await field.click(timeout=PORTAL_CONTROL_TIMEOUT_MS, click_count=3)
        await field.type(value, delay=20)
        await field.press("Tab")
    await page.locator("#submit").first.click(timeout=PORTAL_CONTROL_TIMEOUT_MS)
    await page.wait_for_load_state("networkidle")


async def extract_notice_rows(page, *, page_number: int) -> list[dict]:
    rows = await page.evaluate(
        r"""
        ({ pageNumber }) => Array.from(document.querySelectorAll('table tbody tr'))
          .map((tr) => {
            const cells = Array.from(tr.children);
            const text = cells.map((td) => (td.textContent || '').replace(/\s+/g, ' ').trim());
            if (text.length < 6 || !text[0] || text[0] === 'No Records Found') return null;
            const headers = Array.from(tr.closest('table')?.querySelectorAll('thead th') || [])
              .map((th) => (th.textContent || '').replace(/\s+/g, ' ').trim());
            const indexFor = (pattern) => {
              const found = headers.findIndex((header) => pattern.test(header));
              return found >= 0 && found < text.length ? found : -1;
            };
            const idIndex = indexFor(/notice.*(?:order)?.*id/i);
            const typeIndex = indexFor(/^type$/i);
            const descriptionIndex = indexFor(/description/i);
            const issuedIndex = indexFor(/date of issuance|issue date/i);
            const dueIndex = indexFor(/due date/i);
            const actionIndex = indexFor(/^action$/i);
            const missingHeaders = [idIndex, typeIndex, descriptionIndex, issuedIndex, dueIndex, actionIndex]
              .some((index) => index < 0) ? ['missing_required_headers'] : [];
            const actionCell = cells[actionIndex];
            const actions = actionCell ? Array.from(actionCell.querySelectorAll('a,button'))
              .filter((node) => {
                const style = window.getComputedStyle(node);
                return style.display !== 'none' && style.visibility !== 'hidden';
              })
              .map((node) => {
                const label = (node.textContent || node.getAttribute('aria-label') || '')
                  .replace(/\s+/g, ' ').trim();
                const evidence = Array.from(node.attributes)
                  .map((attribute) => `${attribute.name}=${attribute.value || ''}`).join(' ');
                let classification = 'unknown';
                if (/getGSTR3A|dwnldSuppDoc|download-doc(?:-secure)?/i.test(evidence)) classification = 'download';
                else if (/clickView/i.test(evidence)) classification = 'case_view';
                return { label, classification };
              }) : [];
            // Portal rows carry isRead ('Y'/'N') rendered as tr.read / tr.notread;
            // unviewed notices are bold. Deliberately NOT captured (product decision
            // : app read-state is independent. If ever needed, read the
            // row class list or underlying JSON model, never cell text.
            return {
              notice_id: text[idIndex] || '', type: text[typeIndex] || '', description: text[descriptionIndex] || '',
              issued_date: text[issuedIndex] || '', due_date: text[dueIndex] || '', action: text[actionIndex] || '',
              extra_columns: Object.fromEntries(headers.map((header, index) => [header, text[index] || ''])
                .filter(([, value], index) => value && ![idIndex, typeIndex, descriptionIndex, issuedIndex, dueIndex, actionIndex].includes(index))),
              actions, capture_warnings: missingHeaders, _page_number: pageNumber,
            };
          }).filter(Boolean)
        """,
        {"pageNumber": page_number},
    )
    return [dict(row) for row in rows or []]


async def go_to_first_notice_page(page) -> None:
    for _ in range(MAX_NOTICE_PORTAL_PAGES):
        candidate = page.locator("ul.pagination li").filter(has_text="«").first
        if await candidate.count() == 0:
            return
        cls = (await candidate.get_attribute("class") or "").lower()
        disabled = (await candidate.get_attribute("aria-disabled") or "").lower()
        if "disabled" in cls or disabled == "true":
            return
        try:
            await candidate.locator("a").first.click(timeout=4_000)
        except Exception:
            await candidate.click(timeout=4_000)
        await page.wait_for_load_state("networkidle")


async def go_to_next_notice_page(page) -> bool:
    candidates = (
        page.locator("ul.pagination li").filter(has_text="»").last,
        page.get_by_role("link", name=re.compile(r"^next$", re.I)).first,
        page.locator('a[aria-label*="Next" i], a[title*="Next" i]').first,
    )
    for candidate in candidates:
        try:
            if await candidate.count() == 0:
                continue
            cls = (await candidate.get_attribute("class") or "").lower()
            disabled = (await candidate.get_attribute("aria-disabled") or "").lower()
            if "disabled" in cls or disabled == "true":
                continue
            try:
                await candidate.locator("a").first.click(timeout=4_000)
            except Exception:
                await candidate.click(timeout=4_000)
            await page.wait_for_load_state("networkidle")
            await asyncio.sleep(0.4)
            return True
        except Exception:
            continue
    return False


async def _next_notice_page_available(page) -> bool:
    candidates = (
        page.locator("ul.pagination li").filter(has_text="Â»").last,
        page.get_by_role("link", name=re.compile(r"^next$", re.I)).first,
        page.locator('a[aria-label*="Next" i], a[title*="Next" i]').first,
    )
    for candidate in candidates:
        try:
            if await candidate.count() == 0:
                continue
            cls = (await candidate.get_attribute("class") or "").lower()
            disabled = (await candidate.get_attribute("aria-disabled") or "").lower()
            if "disabled" not in cls and disabled != "true":
                return True
        except Exception:
            continue
    return False


async def _scan_pass(page, progress_callback=None, checkpoint=None) -> NoticeDashboardScan:
    await go_to_first_notice_page(page)
    result = NoticeDashboardScan()
    seen_pages: set[str] = set()
    # Product guardrail: each Basic phase checks at most five GST notice dashboard
    # pages. Detailed Sync reuses the same bounded snapshot. Increase this only
    # through an explicit product decision because it changes coverage and runtime.
    for page_number in range(1, MAX_NOTICE_PORTAL_PAGES + 1):
        if checkpoint:
            await checkpoint()
        if progress_callback:
            progress_callback(f"Scanning notice page {page_number}")
        rows = await extract_notice_rows(page, page_number=page_number)
        if any("missing_required_headers" in row.get("capture_warnings", []) for row in rows):
            result.status = "partial"
            result.issue_codes.append("missing_required_headers")
        signature = _rows_signature(rows)
        if signature in seen_pages:
            result.status = "partial"
            result.issue_codes.append("pagination_incomplete")
            break
        seen_pages.add(signature)
        result.rows.extend(rows)
        result.pages_scanned = page_number
        if page_number == MAX_NOTICE_PORTAL_PAGES:
            if await _next_notice_page_available(page):
                result.status = "limited"
                result.portal_page_limit_reached = True
                result.issue_codes.append("portal_page_limit_reached")
            break
        if not await go_to_next_notice_page(page):
            break
    result.rows = _union_rows(result.rows)
    return result


def _union_rows(*groups: list[dict]) -> list[dict]:
    output: dict[str, dict] = {}
    for rows in groups:
        for row in rows:
            key = normalize_ws(row.get("notice_id")).casefold() or _rows_signature([row])
            existing = output.get(key)
            comparable = {key: value for key, value in row.items() if key not in {"_page_number", "actions", "action", "capture_warnings"}}
            existing_comparable = {
                key: value for key, value in (existing or {}).items()
                if key not in {"_page_number", "actions", "action", "capture_warnings", "source_variants", "identity_conflict"}
            }
            if existing and existing_comparable != comparable:
                variants = list(existing.get("source_variants") or [dict(existing)])
                variants.append(dict(row))
                existing["source_variants"] = variants
                existing["identity_conflict"] = True
            elif existing:
                actions = {json.dumps(item, sort_keys=True): item for item in [*existing.get("actions", []), *row.get("actions", [])]}
                existing["actions"] = [actions[key] for key in sorted(actions)]
                existing["capture_warnings"] = sorted(set(existing.get("capture_warnings", [])) | set(row.get("capture_warnings", [])))
            else:
                output[key] = dict(row)
    return list(output.values())


async def scan_notice_dashboard(page, progress_callback=None, checkpoint=None) -> NoticeDashboardScan:
    try:
        await page.locator("table").first.wait_for(state="visible", timeout=PORTAL_CONTROL_TIMEOUT_MS)
        header_text = normalize_ws(await page.locator("table thead").first.inner_text()).casefold()
    except PlaywrightTimeoutError as exc:
        raise PortalControlUnavailable("The Notices dashboard table did not become available.") from exc
    except Exception as exc:
        raise RuntimeError("The Notices dashboard layout could not be recognized.") from exc
    if "action" not in header_text or not any(token in header_text for token in ("notice", "order")):
        raise RuntimeError("The Notices dashboard layout could not be recognized.")
    return await _scan_pass(page, progress_callback, checkpoint)


async def locate_notice_row(page, notice_id: str):
    await go_to_first_notice_page(page)
    for _ in range(MAX_NOTICE_PORTAL_PAGES):
        row = page.locator("table tbody tr").filter(has_text=notice_id).first
        if await row.count():
            return row
        if not await go_to_next_notice_page(page):
            break
    raise RuntimeError("The notice row could not be located on the current dashboard.")


async def recover_to_notice_list(page) -> None:
    if NOTICE_URL_FRAGMENT in str(page.url or "").lower():
        return
    try:
        breadcrumb = page.locator('a[href*="/services/auth/notices"]').last
        await breadcrumb.click(timeout=8_000)
        await page.wait_for_load_state("networkidle")
    except Exception:
        if not await navigate_to_notice_dashboard(page):
            logger.warning("[NOTICES] Could not recover to the notices dashboard")
