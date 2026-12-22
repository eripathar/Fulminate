from __future__ import annotations

from Application.storage_paths import logs_root

import re
import time
import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from playwright.async_api import Page

from .portal import SearchTpRecord
from .place_of_business import extract_place_of_business_rows
from .service import SearchTpProgress
from .workbook import reserve_search_tp_output_path, write_search_tp_workbook
from .recovery_models import RecoveryAudit

GST_SAFE_URL = "https://www.gst.gov.in/"


async def run_search_tp_with_login(
    *,
    page: Page,
    gstins: list[str],
    download_root: Path,
    check_filing_status: bool = True,
    filing_fy_limit: int | None = 0,
    save_screenshots: bool = False,
    recovery_audits: list[RecoveryAudit] | None = None,
    progress_callback: Callable[[SearchTpProgress], Awaitable[None] | None] | None = None,
) -> tuple[Path, list[SearchTpRecord]]:
    if not gstins:
        raise ValueError("No valid GSTINs to search.")

    with reserve_search_tp_output_path(download_root) as output_path:
        screenshot_dir = output_path.parent / output_path.stem if save_screenshots else None
        records: list[SearchTpRecord] = []
        total = len(gstins)
        await _open_search_by_gstin(page)

        for index, gstin in enumerate(gstins, start=1):
            await _progress(progress_callback, SearchTpProgress(index - 1, total, gstin, "running", f"Searching taxpayer {index}/{total} with active login"))
            try:
                record = await _search_logged_in_gstin(page, gstin, check_filing_status=check_filing_status, filing_fy_limit=filing_fy_limit)
                await _save_logged_in_screenshot(page, record, screenshot_dir, index)
            except Exception as exc:
                record = SearchTpRecord(gstin=str(gstin).strip().upper(), note=str(exc)[:260])
            records.append(record)
            status = "found" if record.legal_name or record.trade_name or record.status else "not_found"
            await _progress(progress_callback, SearchTpProgress(index, total, gstin, status, f"Taxpayer {index}/{total} captured with active login"))

        await _progress(progress_callback, SearchTpProgress(total, total, "", "compiling", "Workbook data compiled"))
        write_search_tp_workbook(records, output_path, recovery_audits=recovery_audits or [])
    return output_path, records


async def _save_logged_in_screenshot(
    page: Page,
    record: SearchTpRecord,
    screenshot_dir: Path | None,
    screenshot_index: int,
) -> None:
    if screenshot_dir is None:
        return
    try:
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        legal = _safe_filename_part(record.legal_name)
        trade = _safe_filename_part(record.trade_name, fallback="NoTradeName")
        path = _next_png_path(screenshot_dir, f"{screenshot_index}. {record.gstin}_{legal}_{trade}.png")
        await page.screenshot(path=str(path), full_page=True)
    except Exception:
        return


def _safe_filename_part(value: str, fallback: str = "Unknown") -> str:
    cleaned = re.sub(r"[^\w .&()-]+", "_", str(value or "").strip(), flags=re.UNICODE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return (cleaned or fallback)[:80]


def _next_png_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    for index in range(2, 10_000):
        next_candidate = directory / f"{stem} ({index}){suffix}"
        if not next_candidate.exists():
            return next_candidate
    return directory / f"{stem} ({int(time.time())}){suffix}"


async def _progress(
    callback: Callable[[SearchTpProgress], Awaitable[None] | None] | None,
    progress: SearchTpProgress,
) -> None:
    if callback is None:
        return
    result = callback(progress)
    if hasattr(result, "__await__"):
        await result  # type: ignore[misc]


async def _gstin_input(page: Page):
    primary = page.locator("#for_gstin, input[name='for_gstin']").first
    try:
        await primary.wait_for(state="visible", timeout=3_000)
        return primary
    except Exception:
        pass

    attr_fallback = page.locator(
        "input[placeholder*='GSTIN'], input[aria-label*='GSTIN'], "
        "input[id*='gstin'], input[id*='GSTIN'], input[name*='gstin'], input[name*='GSTIN']"
    ).first
    try:
        await attr_fallback.wait_for(state="visible", timeout=3_000)
        return attr_fallback
    except Exception:
        pass

    dom_fallback = await _mark_visible_input(page, r"GSTIN|UIN")
    await dom_fallback.wait_for(state="visible", timeout=3_000)
    return dom_fallback


async def _mark_visible_input(page: Page, pattern: str):
    attr = "data-search-tp-input-target"
    await page.evaluate(
        """({ pattern, attr }) => {
            const rx = new RegExp(pattern, 'i');
            const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
            const visible = (el) => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return !el.disabled && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
            };
            for (const el of Array.from(document.querySelectorAll(`[${attr}]`))) {
                el.removeAttribute(attr);
            }
            const target = Array.from(document.querySelectorAll('input, textarea'))
                .find((el) => visible(el) && rx.test(clean([
                    el.id, el.name, el.placeholder, el.getAttribute('aria-label'),
                    el.getAttribute('formcontrolname'), el.getAttribute('ng-model')
                ].join(' '))));
            if (!target) throw new Error(`No visible input matched ${pattern}`);
            target.setAttribute(attr, '1');
        }""",
        {"pattern": pattern, "attr": attr},
    )
    return page.locator(f"[{attr}='1']").first


async def _click_visible_text(page: Page, selector: str, pattern: str) -> None:
    attr = "data-search-tp-click-target"
    await page.evaluate(
        """({ selector, pattern, attr }) => {
            const rx = new RegExp(pattern, 'i');
            const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
            const visible = (el) => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
            };
            for (const el of Array.from(document.querySelectorAll(`[${attr}]`))) {
                el.removeAttribute(attr);
            }
            const matches = Array.from(document.querySelectorAll(selector));
            const target = matches.find((el) => visible(el) && rx.test(clean(el.innerText || el.value || el.getAttribute('aria-label') || el.textContent)));
            if (!target) {
                throw new Error(`No visible element matched ${pattern}`);
            }
            target.setAttribute(attr, '1');
        }""",
        {"selector": selector, "pattern": pattern, "attr": attr},
    )
    await page.locator(f"[{attr}='1']").first.click(timeout=20_000)


async def _click_with_fallbacks(
    page: Page,
    *,
    primary: str,
    fallback: str,
    selector: str,
    pattern: str,
    timeout_ms: int = 8_000,
) -> None:
    try:
        await page.locator(primary).first.click(timeout=timeout_ms)
        return
    except Exception:
        pass
    try:
        await page.locator(fallback).first.click(timeout=timeout_ms)
        return
    except Exception:
        pass
    await _click_visible_text(page, selector, pattern)


async def _open_search_by_gstin(page: Page) -> None:
    if page.is_closed():
        raise RuntimeError("Portal browser is closed.")
    if "gst.gov.in" not in page.url.lower():
        await page.goto(GST_SAFE_URL, wait_until="domcontentloaded", timeout=60_000)
    await page.wait_for_load_state("networkidle", timeout=30_000)
    await _click_with_fallbacks(
        page,
        primary="button:has-text('Search Taxpayer')",
        fallback="a.dropdown-toggle:has-text('Search Taxpayer'), a[role='button']:has-text('Search Taxpayer')",
        selector="button, a, [role='button']",
        pattern=r"Search\s+Taxpayer",
    )
    await _click_with_fallbacks(
        page,
        primary="a[href*='/services/auth/searchtp']:has-text('Search by GSTIN/UIN')",
        fallback="a[href*='/services/searchtp']:has-text('Search by GSTIN/UIN')",
        selector="a, button, [role='menuitem']",
        pattern=r"Search\s+by\s+GSTIN/UIN",
    )
    await page.wait_for_load_state("networkidle", timeout=30_000)
    await _gstin_input(page)


async def _search_logged_in_gstin(
    page: Page,
    gstin: str,
    *,
    check_filing_status: bool,
    filing_fy_limit: int | None,
) -> SearchTpRecord:
    value = str(gstin or "").strip().upper()
    box = await _gstin_input(page)
    await box.fill(value)
    await _click_with_fallbacks(
        page,
        primary="#lotsearch",
        fallback="button[type='submit']:has-text('Search'), button:has-text('Search')",
        selector="button, input[type='button'], input[type='submit']",
        pattern=r"^Search$",
    )
    await page.wait_for_load_state("networkidle", timeout=30_000)
    await page.wait_for_function(
        """(gstin) => document.body && new RegExp(`Search Result based on GSTIN/UIN\\\\s*:\\\\s*${gstin}`, 'i').test(document.body.innerText || '')""",
        arg=value,
        timeout=30_000,
    )

    data = await _extract_logged_in_result(page)
    record = SearchTpRecord(
        gstin=value,
        legal_name=data.get("Legal Name of Business", ""),
        trade_name=data.get("Trade Name", ""),
        registration_date=data.get("Date of Registration", ""),
        constitution=data.get("Constitution of Business", ""),
        status=data.get("GSTIN / UIN Status", ""),
        taxpayer_type=data.get("Taxpayer Type", ""),
        centre_jurisdiction=data.get("Administrative Office", ""),
        state_jurisdiction=data.get("Other Office", ""),
        principal_address=data.get("Principal Place of Business", ""),
        aadhaar_authenticated=data.get("Whether Aadhaar Authenticated?", ""),
        aadhaar_auth_date=data.get("Aadhaar Auth Date", ""),
        ekyc_verified=data.get("Whether e-KYC Verified?", ""),
        core_business_activity=data.get("Nature Of Core Business Activity", ""),
        business_activities=data.get("Nature of Business Activities", ""),
        note="with_login",
        hsn_rows=data.get("_hsn_rows", []),
        raw=data,
    )
    await _open_profile_tab(page)
    if check_filing_status:
        filing_rows = await _extract_filing_rows(page, filing_fy_limit)
        frequency_rows = await _extract_frequency_rows(page)
        record = replace(record, filing_rows=filing_rows, frequency_rows=frequency_rows)
    raw = dict(record.raw or {})
    raw["liability_rows"] = await _extract_liability_rows(page)
    raw["ewb_rows"] = await _extract_ewb_rows(page)
    principal_address, place_rows = await extract_place_of_business_rows(page)
    if principal_address:
        raw["Principal Place of Business"] = principal_address
        record = replace(record, principal_address=principal_address)
    raw["place_of_business_rows"] = place_rows
    return replace(record, raw=raw)


async def _reset_logged_in_search_result(page: Page, gstin: str) -> None:
    try:
        await _open_search_by_gstin(page)
        box = await _gstin_input(page)
        await box.fill(gstin)
        await _click_with_fallbacks(
            page,
            primary="#lotsearch",
            fallback="button[type='submit']:has-text('Search'), button:has-text('Search')",
            selector="button, input[type='button'], input[type='submit']",
            pattern=r"^Search$",
        )
        await page.wait_for_load_state("networkidle", timeout=30_000)
        await page.wait_for_function(
            """(gstin) => document.body && new RegExp(`Search Result based on GSTIN/UIN\\\\s*:\\\\s*${gstin}`, 'i').test(document.body.innerText || '')""",
            arg=gstin,
            timeout=30_000,
        )
    except Exception:
        return


async def _open_profile_tab(page: Page) -> None:
    try:
        activated = bool(
            await page.evaluate(
                """() => {
                    const link = Array.from(document.querySelectorAll('a[href="#partners"]'))
                        .find((el) => (el.innerText || el.textContent || '').trim().toLowerCase() === 'profile');
                    if (!link) return false;
                    link.scrollIntoView({ block: 'center', inline: 'center' });
                    if (window.jQuery && typeof window.jQuery(link).tab === 'function') {
                        window.jQuery(link).tab('show');
                    } else {
                        link.click();
                    }
                    return true;
                }"""
            )
        )
        if not activated:
            await _click_with_fallbacks(
                page,
                primary="a[href='#partners']:has-text('Profile')",
                fallback="a[data-show-tab][href='#partners']",
                selector="a, button, [role='tab']",
                pattern=r"^Profile$",
            )
        await page.wait_for_timeout(300)
    except Exception:
        pass


def _unique_section_rows(rows: list[dict[str, str]], keys: tuple[str, ...]) -> list[dict[str, str]]:
    seen: set[tuple[str, ...]] = set()
    unique: list[dict[str, str]] = []
    for row in rows:
        marker = tuple(str(row.get(key) or "").strip() for key in keys)
        if marker in seen:
            continue
        seen.add(marker)
        unique.append(row)
    return unique


async def _extract_logged_in_result(page: Page) -> dict[str, Any]:
    return await page.evaluate(
        """() => {
            const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
            const lines = (el) => Array.from(el.querySelectorAll('li')).map((li) => clean(li.innerText)).filter(Boolean).join('\\n');
            const out = {};
            for (const p of Array.from(document.querySelectorAll('p'))) {
                const label = clean(p.innerText);
                if (!label || label.length > 80) continue;
                const box = p.parentElement;
                const strongs = box ? Array.from(box.querySelectorAll('strong')).map((s) => clean(s.innerText)).filter(Boolean) : [];
                if (strongs.length) out[label] = strongs.join(' ');
            }
            for (const label of ['Administrative Office', 'Other Office']) {
                const p = Array.from(document.querySelectorAll('p')).find((el) => clean(el.innerText) === label);
                const box = p && p.parentElement;
                const text = box ? lines(box) : '';
                if (text) out[label] = text;
            }
            for (const heading of ['Nature Of Core Business Activity', 'Nature of Business Activities', 'Name of the Proprietor / Director(s) / Promoter(s)']) {
                const node = Array.from(document.querySelectorAll('h4')).find((el) => clean(el.innerText).includes(heading));
                const box = node && node.parentElement;
                const listText = box ? lines(box) : '';
                const text = listText || clean(box ? box.innerText.replace(node.innerText, '') : '');
                if (text) out[heading] = text;
            }
            const hsn = [];
            const table = Array.from(document.querySelectorAll('table')).find((tbl) => clean(tbl.innerText).includes('HSN') && clean(tbl.innerText).includes('Description'));
            if (table) {
                for (const tr of Array.from(table.querySelectorAll('tbody tr')).slice(1)) {
                    const cells = Array.from(tr.querySelectorAll('td')).map((td) => clean(td.innerText));
                    if (cells[0]) hsn.push({category: 'Goods', code: cells[0], description: cells[1] || ''});
                    if (cells[2]) hsn.push({category: 'Services', code: cells[2], description: cells[3] || ''});
                }
            }
            out._hsn_rows = hsn;
            return out;
        }"""
    )


async def _extract_filing_rows(page: Page, fy_limit: int | None) -> list[dict[str, str]]:
    try:
        await _click_with_fallbacks(
            page,
            primary="#filingTable",
            fallback="button[data-ng-click*='getFinYearDropdown'], button[ng-click*='getFinYearDropdown']",
            selector="button, a, input[type='button']",
            pattern=r"Show\s+Filing\s+Table",
        )
    except Exception:
        pass
    rows: list[dict[str, str]] = []
    fy_select = await _filing_fy_select(page)
    try:
        await fy_select.wait_for(state="visible", timeout=10_000)
    except Exception:
        return await _read_filing_tables(page)
    labels = await fy_select.locator("option").all_inner_texts()
    labels = [label.strip() for label in labels if label.strip() and not re.search(r"select", label, re.I)]
    if fy_limit is not None:
        labels = labels[: max(1, int(fy_limit) + 1)]
    for label in labels:
        try:
            await fy_select.select_option(label=label)
            await _click_filing_panel_search(page)
            try:
                await page.wait_for_load_state("networkidle", timeout=8_000)
            except Exception:
                pass
            try:
                await _wait_for_logged_in_section(page, r"Filing details|Date of filing", timeout_ms=12_000)
            except Exception:
                pass
            await page.wait_for_timeout(300)
            rows.extend(await _read_filing_tables(page))
        except Exception:
            continue
    unique_rows = _unique_section_rows(rows, ("return_type", "financial_year", "tax_period", "date_of_filing", "status"))
    if not unique_rows:
        await _dump_filing_debug(page)
    return unique_rows


async def _dump_filing_debug(page: Page) -> None:
    try:
        debug_dir = logs_root() / "search-taxpayer"
        debug_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        payload = await page.evaluate(
            """() => {
                const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
                const visible = (el) => {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
                };
                return {
                    url: location.href,
                    body: clean(document.body?.innerText || '').slice(0, 8000),
                    buttons: Array.from(document.querySelectorAll('button,a,input[type="button"],input[type="submit"]')).filter(visible).map((el) => ({
                        tag: el.tagName, id: el.id, text: clean(el.innerText || el.value || el.textContent),
                        cls: String(el.className || ''), ng: el.getAttribute('ng-click') || el.getAttribute('data-ng-click') || ''
                    })).slice(0, 140),
                    selects: Array.from(document.querySelectorAll('select')).filter(visible).map((el) => ({
                        id: el.id, name: el.name, model: el.getAttribute('ng-model') || el.getAttribute('data-ng-model') || '',
                        text: Array.from(el.options || []).map((option) => clean(option.textContent)).join('|')
                    })),
                    tables: Array.from(document.querySelectorAll('table')).filter(visible).map((table, index) => ({
                        index,
                        headers: Array.from(table.querySelectorAll('th, tr:first-child td')).map((cell) => clean(cell.innerText || cell.textContent)),
                        text: clean(table.innerText || table.textContent).slice(0, 2000)
                    })).slice(0, 40),
                };
            }"""
        )
        (debug_dir / f"filing-empty-{stamp}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception:
        return


async def _filing_fy_select(page: Page):
    attr = "data-search-tp-filing-fy-select"
    await page.evaluate(
        """(attr) => {
            const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
            const visible = (el) => {
                const rect = el.getBoundingClientRect();
                const style = getComputedStyle(el);
                return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
            };
            for (const el of Array.from(document.querySelectorAll(`[${attr}]`))) {
                el.removeAttribute(attr);
            }
            const selects = Array.from(document.querySelectorAll('select')).filter(visible);
            const target = selects.find((select) => {
                const text = Array.from(select.options || []).map((option) => clean(option.textContent)).join(' ');
                const idText = clean([select.id, select.name, select.getAttribute('data-ng-model'), select.getAttribute('ng-model')].join(' '));
                return /20\\d{2}\\s*-\\s*\\d{2}/.test(text) || /fin|year/i.test(idText);
            }) || selects.find((select) => /financial year|fin/i.test(clean(select.parentElement?.innerText)));
            if (!target) return false;
            target.setAttribute(attr, '1');
            return true;
        }""",
        attr,
    )
    return page.locator(f"[{attr}='1']").first


async def _click_filing_panel_search(page: Page) -> None:
    clicked = bool(
        await page.evaluate(
            """() => {
                const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
                const visible = (el) => {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
                };
                const select = document.querySelector('[data-search-tp-filing-fy-select="1"]');
                const nodes = Array.from(document.querySelectorAll('button.srchbtn, button, input[type="button"], input[type="submit"], a')).filter(visible);
                const target = nodes.find((el) => {
                    if (!/^search$/i.test(clean(el.innerText || el.value || el.textContent))) return false;
                    return !select || Boolean(el.compareDocumentPosition(select) & Node.DOCUMENT_POSITION_PRECEDING);
                }) || nodes.find((el) => /^search$/i.test(clean(el.innerText || el.value || el.textContent)));
                if (!target) return false;
                target.scrollIntoView({ block: 'center', inline: 'center' });
                target.click();
                return true;
            }"""
        )
    )
    if not clicked:
        raise RuntimeError("Filing table Search button not found.")


async def _read_filing_tables(page: Page) -> list[dict[str, str]]:
    return await page.evaluate(
        """() => {
            const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
            const visible = (el) => {
                const rect = el.getBoundingClientRect();
                const style = getComputedStyle(el);
                return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
            };
            const firstFollowingTable = (el) => {
                const result = document.evaluate('following::table[1]', el, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
                const table = result.singleNodeValue;
                return table && visible(table) ? table : null;
            };
            const parseTable = (table, returnType) => {
                const out = [];
                const headerCells = Array.from(table.querySelectorAll('thead th, thead td, tr:first-child th, tr:first-child td'));
                const headers = headerCells.map((th) => clean(th.innerText || th.textContent).toLowerCase());
                const rows = Array.from(table.querySelectorAll('tbody tr'));
                const bodyRows = rows.length ? rows : Array.from(table.querySelectorAll('tr')).slice(1);
                for (const tr of bodyRows) {
                    const cells = Array.from(tr.querySelectorAll('td')).map((td) => clean(td.innerText));
                    if (cells.length < 4 || /no\\s+records|no\\s+data/i.test(cells.join(' '))) continue;
                    const row = {};
                    headers.forEach((header, index) => row[header] = cells[index] || '');
                    const financialYear = row['financial year'] || cells[0] || '';
                    const taxPeriod = row['tax period'] || cells[1] || '';
                    const dateOfFiling = row['date of filing'] || row['date of filing '] || cells[2] || '';
                    const status = row['status'] || cells[3] || '';
                    if (!financialYear || !taxPeriod) continue;
                    out.push({
                        return_type: returnType,
                        financial_year: financialYear,
                        tax_period: taxPeriod,
                        date_of_filing: dateOfFiling,
                        status,
                    });
                }
                return out;
            };
            const rows = [];
            const returnTypeFrom = (text) => {
                const match = clean(text).match(/Filing details for\\s+(GSTR\\s*-?\\s*3B|GSTR\\s*-?\\s*1\\s*\\/\\s*IFF|GSTR\\s*9C|GSTR\\s*9)\\b/i);
                return match ? clean(match[1]).replace(/\\s+/g, '').replace('GSTR1/IFF', 'GSTR-1/IFF') : '';
            };
            const headingNodes = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,p,div,span,strong'))
                .filter(visible)
                .map((el) => ({ el, text: clean(el.innerText || el.textContent) }))
                .map((item) => ({ ...item, returnType: returnTypeFrom(item.text) }))
                .filter((item) => item.returnType);
            for (const item of headingNodes) {
                const table = firstFollowingTable(item.el);
                if (!table) continue;
                rows.push(...parseTable(table, item.returnType));
            }
            if (rows.length) return rows;
            const previousHeading = (table) => {
                let node = table;
                for (let guard = 0; node && guard < 80; guard += 1) {
                    let prev = node.previousElementSibling;
                    while (prev) {
                        const text = clean(prev.innerText || prev.textContent);
                        const match = text.match(/Filing details for\\s+([^\\n]+)/i);
                        if (match) return clean(match[1]);
                        const nested = Array.from(prev.querySelectorAll('h1,h2,h3,h4,h5,h6,p,div,span,strong'))
                            .map((el) => clean(el.innerText || el.textContent))
                            .find((text) => /Filing details for\\s+/i.test(text));
                        if (nested) return clean(nested.replace(/^.*?Filing details for\\s+/i, ''));
                        prev = prev.previousElementSibling;
                    }
                    node = node.parentElement;
                }
                return '';
            };
            for (const table of Array.from(document.querySelectorAll('table')).filter(visible)) {
                const text = clean(table.innerText);
                if (!/Financial Year/i.test(text) || !/Tax Period/i.test(text) || !/Date of Filing|Status/i.test(text)) continue;
                const returnType = previousHeading(table) || 'Filing';
                rows.push(...parseTable(table, returnType));
            }
            return rows;
        }"""
    )


async def _extract_frequency_rows(page: Page) -> list[dict[str, str]]:
    try:
        await _click_with_fallbacks(
            page,
            primary="#profileTable",
            fallback="button[data-ng-click*='getProfileData'], button[ng-click*='getProfileData']",
            selector="button, a, input[type='button']",
            pattern=r"SHOW\s+RETURN\s+FILING\s+FREQUENCY",
        )
    except Exception:
        pass
    await _wait_for_logged_in_section(page, r"Return Filing Frequency|Frequency|Quarter", timeout_ms=12_000)
    return await page.evaluate(
        """() => {
            const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
            const visible = (el) => {
                const rect = el.getBoundingClientRect();
                const style = getComputedStyle(el);
                return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
            };
            const table = Array.from(document.querySelectorAll('table')).filter(visible).find((tbl) => {
                const text = clean(tbl.innerText);
                const headers = Array.from(tbl.querySelectorAll('th, tr:first-child td')).map((th) => clean(th.innerText || th.textContent).toLowerCase());
                const hasQuarterHeaders = headers.some((header) => /\\bq1\\b|apr\\s*-\\s*jun/i.test(header))
                    && headers.some((header) => /\\bq2\\b|jul\\s*-\\s*sep/i.test(header));
                return text.includes('Financial Year') && (/Return Filing Frequency|Frequency|Quarter/i.test(text) || hasQuarterHeaders);
            });
            if (!table) return [];
            const headers = Array.from(table.querySelectorAll('th')).map((th) => clean(th.innerText).toLowerCase());
            const hasQuarterHeaders = headers.some((header) => /\\bq1\\b|apr\\s*-\\s*jun/i.test(header))
                && headers.some((header) => /\\bq2\\b|jul\\s*-\\s*sep/i.test(header));
            if (!hasQuarterHeaders) return [];
            return Array.from(table.querySelectorAll('tbody tr')).map((tr) => {
                const c = Array.from(tr.querySelectorAll('td')).map((td) => clean(td.innerText));
                const valueAt = (names, fallback) => {
                    const index = headers.findIndex((header) => names.some((name) => header.includes(name)));
                    return index >= 0 ? c[index] || '' : '';
                };
                return {
                    financial_year: valueAt(['financial year'], 0),
                    q1: valueAt(['q1', 'apr'], 0),
                    q2: valueAt(['q2', 'jul'], 0),
                    q3: valueAt(['q3', 'oct'], 0),
                    q4: valueAt(['q4', 'jan'], 0),
                };
            }).filter((row) => row.financial_year);
        }"""
    )


async def _extract_liability_rows(page: Page) -> list[dict[str, str]]:
    try:
        await _click_with_fallbacks(
            page,
            primary="#liabilitypaidpercentage",
            fallback="button[data-ng-click*='getLiabilityPaidPercentage'], button[ng-click*='getLiabilityPaidPercentage']",
            selector="button, a, input[type='button']",
            pattern=r"LIABILITY\s+PAID\s+PERCENTAGE",
        )
    except Exception:
        pass
    await _wait_for_logged_in_section(page, r"%\\s*of\\s*Liability\\s*paid|Current Financial Year|Previous Financial Year", timeout_ms=12_000)
    return await page.evaluate(
        """() => {
            const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
            const visible = (el) => {
                const rect = el.getBoundingClientRect();
                const style = getComputedStyle(el);
                return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
            };
            const sectionFor = (table) => {
                let node = table;
                for (let guard = 0; node && guard < 80; guard += 1) {
                    let prev = node.previousElementSibling;
                    while (prev) {
                        const text = clean(prev.innerText || prev.textContent);
                        if (/Current Financial Year/i.test(text)) return 'Current Financial Year';
                        if (/Previous Financial Year/i.test(text)) return 'Previous Financial Year';
                        prev = prev.previousElementSibling;
                    }
                    node = node.parentElement;
                }
                const tableLeft = table.getBoundingClientRect().left;
                const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,p,div,span,strong'))
                    .filter((el) => visible(el) && /Current Financial Year|Previous Financial Year/i.test(clean(el.innerText || el.textContent)))
                    .map((el) => ({ text: clean(el.innerText || el.textContent), rect: el.getBoundingClientRect() }))
                    .filter((item) => item.rect.top <= table.getBoundingClientRect().top + 5);
                if (!headings.length) return '';
                headings.sort((a, b) => Math.abs(a.rect.left - tableLeft) - Math.abs(b.rect.left - tableLeft));
                return /Current Financial Year/i.test(headings[0].text) ? 'Current Financial Year' : 'Previous Financial Year';
            };
            const rows = [];
            for (const table of Array.from(document.querySelectorAll('table')).filter(visible)) {
                const headers = Array.from(table.querySelectorAll('th')).map((th) => clean(th.innerText).toLowerCase());
                const text = clean(table.innerText);
                if (!/Financial Year/i.test(text) || !/Tax Period/i.test(text) || !/%\\s*of\\s*Liability\\s*paid/i.test(text)) continue;
                const section = sectionFor(table);
                for (const tr of Array.from(table.querySelectorAll('tbody tr'))) {
                    const c = Array.from(tr.querySelectorAll('td')).map((td) => clean(td.innerText));
                    if (c.length < 3) continue;
                    const fyIndex = headers.findIndex((header) => header.includes('financial year'));
                    const periodIndex = headers.findIndex((header) => header.includes('tax period'));
                    const liabilityIndex = headers.findIndex((header) => /liability\\s*paid/i.test(header));
                    rows.push({
                        section,
                        financial_year: c[fyIndex >= 0 ? fyIndex : 0] || '',
                        tax_period: c[periodIndex >= 0 ? periodIndex : 1] || '',
                        liability_paid_percentage: c[liabilityIndex >= 0 ? liabilityIndex : 2] || '',
                    });
                }
            }
            return rows;
        }"""
    )


async def _wait_for_logged_in_section(page: Page, pattern: str, *, timeout_ms: int) -> None:
    try:
        await page.wait_for_function(
            """(pattern) => {
                const rx = new RegExp(pattern, 'i');
                return document.body && rx.test(document.body.innerText || '');
            }""",
            arg=pattern,
            timeout=timeout_ms,
        )
    except Exception:
        return


async def _extract_ewb_rows(page: Page) -> list[dict[str, str]]:
    try:
        await _click_with_fallbacks(
            page,
            primary="#ewaybillTable",
            fallback="button[data-ng-click*='getEwayBillData'], button[ng-click*='getEwayBillData']",
            selector="button, a, input[type='button']",
            pattern=r"E-?WAY\s+BILL\s+HISTORY",
        )
    except Exception:
        pass
    return await page.evaluate(
        """() => {
            const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
            if (/No records found/i.test(document.body.innerText)) return [];
            const table = Array.from(document.querySelectorAll('table')).find((tbl) => /E-?WAY|Generated|Cancelled/i.test(clean(tbl.innerText)));
            if (!table) return [];
            const headers = Array.from(table.querySelectorAll('th')).map((th) => clean(th.innerText));
            return Array.from(table.querySelectorAll('tbody tr')).map((tr) => {
                const cells = Array.from(tr.querySelectorAll('td')).map((td) => clean(td.innerText));
                const row = {};
                headers.forEach((header, index) => row[header || `Column ${index + 1}`] = cells[index] || '');
                return row;
            });
        }"""
    )
