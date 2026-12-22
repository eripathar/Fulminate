from __future__ import annotations

from typing import Any

from playwright.async_api import Page

PROMPT_PAGE_THRESHOLD = 5
PROMPT_TIMEOUT_MS = 10_000


async def extract_place_of_business_rows(page: Page) -> tuple[str, list[dict[str, str]]]:
    try:
        await _click_with_fallbacks(
            page,
            primary="a[href='#auth']:has-text('Place of Business')",
            fallback="a[data-ng-click*='searchTaxpayertable'], a[ng-click*='searchTaxpayertable']",
            selector="a, button, [role='tab']",
            pattern=r"Place\s+of\s+Business",
        )
    except Exception:
        return "", []
    await _wait_for_place_table(page)

    total_pages = await _visible_total_pages(page)
    capture_all = True
    if total_pages > PROMPT_PAGE_THRESHOLD:
        capture_all = await _confirm_large_place_capture(page, total_pages)

    rows: list[dict[str, str]] = []
    seen_pages: set[tuple[str, str]] = set()
    first_principal_address = ""
    while True:
        page_rows = await _read_current_place_rows(page)
        if page_rows:
            marker = (page_rows[0].get("type", ""), page_rows[0].get("address", ""))
            if marker in seen_pages:
                break
            seen_pages.add(marker)
        for row in page_rows:
            if not first_principal_address and row.get("type", "").lower() == "principal":
                first_principal_address = row.get("address", "")
            rows.append(row)
        if not capture_all:
            break
        if not await _click_next_page(page):
            break
    return first_principal_address, rows


async def _click_visible_text(page: Page, selector: str, pattern: str) -> None:
    attr = "data-search-tp-place-click-target"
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
            const target = Array.from(document.querySelectorAll(selector))
                .find((el) => visible(el) && rx.test(clean(el.innerText || el.value || el.getAttribute('aria-label') || el.textContent)));
            if (!target) throw new Error(`No visible element matched ${pattern}`);
            target.setAttribute(attr, '1');
        }""",
        {"selector": selector, "pattern": pattern, "attr": attr},
    )
    await page.locator(f"[{attr}='1']").first.click(timeout=8_000)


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


async def _wait_for_place_table(page: Page) -> None:
    await page.wait_for_function(
        """() => {
            const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
            return Array.from(document.querySelectorAll('table')).some((table) => {
                const text = clean(table.innerText);
                return text.includes('Nature of Business Activities being carried out at Place of Business')
                    && text.includes('Address');
            });
        }""",
        timeout=20_000,
    )


async def _visible_total_pages(page: Page) -> int:
    return int(
        await page.evaluate(
            """() => {
                const nums = Array.from(document.querySelectorAll('a, span'))
                    .map((el) => String(el.textContent || '').trim())
                    .filter((text) => /^\\d+$/.test(text))
                    .map((text) => Number(text));
                return nums.length ? Math.max(...nums) : 1;
            }"""
        )
        or 1
    )


async def _confirm_large_place_capture(page: Page, total_pages: int) -> bool:
    return bool(
        await page.evaluate(
            """({ totalPages, timeoutMs }) => new Promise((resolve) => {
                const old = document.getElementById('__search_tp_place_confirm__');
                if (old) old.remove();
                const overlay = document.createElement('div');
                overlay.id = '__search_tp_place_confirm__';
                overlay.style.cssText = [
                    'position:fixed','inset:0','z-index:2147483647','background:rgba(15,23,42,0.42)',
                    'display:flex','align-items:center','justify-content:center','font-family:system-ui,sans-serif'
                ].join(';');
                const box = document.createElement('div');
                box.style.cssText = [
                    'width:min(420px,calc(100vw - 32px))','background:#fff','border-radius:8px',
                    'box-shadow:0 20px 60px rgba(0,0,0,0.3)','padding:20px','color:#111827'
                ].join(';');
                let remaining = Math.ceil(timeoutMs / 1000);
                box.innerHTML = `
                    <h3 style="margin:0 0 8px;font-size:18px">More than 50 locations found</h3>
                    <p style="margin:0 0 16px;font-size:14px;line-height:1.45">${totalPages} pages of places of business were detected. Capture all locations?</p>
                    <p data-countdown style="margin:0 0 16px;font-size:13px;color:#4b5563">Continuing with Yes in ${remaining}s.</p>
                    <div style="display:flex;justify-content:flex-end;gap:10px">
                        <button data-no type="button" style="padding:8px 14px;border:1px solid #d1d5db;border-radius:6px;background:#fff;cursor:pointer">No</button>
                        <button data-yes type="button" style="padding:8px 14px;border:0;border-radius:6px;background:#1f2937;color:#fff;cursor:pointer">Yes</button>
                    </div>
                `;
                overlay.appendChild(box);
                document.body.appendChild(overlay);
                const done = (value) => {
                    clearInterval(interval);
                    clearTimeout(timer);
                    overlay.remove();
                    resolve(value);
                };
                box.querySelector('[data-no]').addEventListener('click', () => done(false));
                box.querySelector('[data-yes]').addEventListener('click', () => done(true));
                const countdown = box.querySelector('[data-countdown]');
                const interval = setInterval(() => {
                    remaining -= 1;
                    if (countdown) countdown.textContent = `Continuing with Yes in ${Math.max(0, remaining)}s.`;
                }, 1000);
                const timer = setTimeout(() => done(true), timeoutMs);
            })""",
            {"totalPages": total_pages, "timeoutMs": PROMPT_TIMEOUT_MS},
        )
    )


async def _read_current_place_rows(page: Page) -> list[dict[str, str]]:
    rows = await page.evaluate(
        """() => {
            const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
            const table = Array.from(document.querySelectorAll('table')).find((candidate) => {
                const text = clean(candidate.innerText);
                return text.includes('Nature of Business Activities being carried out at Place of Business')
                    && text.includes('Address');
            });
            if (!table) return [];
            return Array.from(table.querySelectorAll('tbody tr')).map((tr) => {
                const cells = Array.from(tr.querySelectorAll('td')).map((td) => clean(td.innerText));
                return {type: cells[0] || '', nature: cells[1] || '', address: cells[2] || ''};
            }).filter((row) => row.type || row.nature || row.address);
        }"""
    )
    return [dict(row) for row in rows if isinstance(row, dict)]


async def _click_next_page(page: Page) -> bool:
    before = await _first_address(page)
    clicked = bool(
        await page.evaluate(
            """() => {
                const links = Array.from(document.querySelectorAll('a'));
                const next = links.find((a) => /»|Â»/.test(String(a.textContent || '').trim()));
                if (!next || next.closest('.disabled') || next.classList.contains('disabledanchor')) return false;
                const style = getComputedStyle(next);
                if (style.pointerEvents === 'none' || style.visibility === 'hidden' || style.display === 'none') return false;
                next.click();
                return true;
            }"""
        )
    )
    if not clicked:
        return False
    try:
        await page.wait_for_function(
            """(before) => {
                const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
                const table = Array.from(document.querySelectorAll('table')).find((candidate) => {
                    const text = clean(candidate.innerText);
                    return text.includes('Nature of Business Activities being carried out at Place of Business')
                        && text.includes('Address');
                });
                const first = table && table.querySelector('tbody tr td:nth-child(3)');
                return first && clean(first.innerText) && clean(first.innerText) !== before;
            }""",
            arg=before,
            timeout=10_000,
        )
    except Exception:
        return False
    return True


async def _first_address(page: Page) -> str:
    return str(
        await page.evaluate(
            """() => {
                const clean = (v) => String(v || '').replace(/\\s+/g, ' ').trim();
                const table = Array.from(document.querySelectorAll('table')).find((candidate) => {
                    const text = clean(candidate.innerText);
                    return text.includes('Nature of Business Activities being carried out at Place of Business')
                        && text.includes('Address');
                });
                const first = table && table.querySelector('tbody tr td:nth-child(3)');
                return first ? clean(first.innerText) : '';
            }"""
        )
        or ""
    )
