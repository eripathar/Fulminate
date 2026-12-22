from __future__ import annotations

import re
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page


def extract_filing_sections(
    page: Page,
    gstin: str,
    *,
    fy_limit: int | None = 0,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    filing_rows: list[dict[str, str]] = []
    try:
        frequency_rows = _extract_filing_frequency(page)
    except Exception:
        frequency_rows = []
    try:
        _wait_for_search_result_or_filing_button(page, gstin)
        _click_show_filing_table(page)
    except Exception:
        return filing_rows, frequency_rows
    fy_select = page.locator("select[name='fin']").first
    fy_options: list[tuple[str, str]] = []
    try:
        fy_select.wait_for(state="visible", timeout=20_000)
        options = fy_select.locator("option")
        for index in range(options.count()):
            label = (options.nth(index).inner_text() or "").strip()
            value = (options.nth(index).get_attribute("value") or label).strip()
            if not label or re.search(r"select", label, re.I):
                continue
            if (label, value) not in fy_options:
                fy_options.append((label, value))
    except Exception:
        fy_options = []
    if not fy_options:
        fy_options = [("", "")]
    if fy_limit is not None:
        fy_options = fy_options[: max(1, int(fy_limit) + 1)]
    for fy, fy_value in fy_options:
        try:
            if fy:
                _select_filing_fy(fy_select, fy, fy_value)
            _click_filing_panel_search(page)
            _wait_for_filing_tables(page, fy)
        except Exception:
            pass
        filing_rows.extend(_extract_filing_rows_for_fy(page, fy))
    return filing_rows, frequency_rows


def _extract_filing_frequency(page: Page) -> list[dict[str, str]]:
    button = page.locator("#profileTable").first
    button.wait_for(state="visible", timeout=10_000)
    button.scroll_into_view_if_needed(timeout=2_000)
    button.click(timeout=3_000)

    table = page.locator("table:has(th:has-text('Financial Year')):visible").last
    table.wait_for(state="visible", timeout=10_000)
    rows: list[dict[str, str]] = []
    seen_fys: set[str] = set()

    for _ in range(3):
        _append_frequency_table_rows(table, rows, seen_fys)
        previous = page.get_by_role(
            "button",
            name=re.compile(r"FILING FREQUENCY OF PREVIOUS FY", re.I),
        ).first
        if not previous.count() or not previous.is_visible() or not previous.is_enabled():
            break
        before_fy = table.locator("tbody tr").first.locator("td").first.inner_text()
        previous.click()
        try:
            page.wait_for_function(
                """(beforeFy) => {
                    const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
                    const table = Array.from(document.querySelectorAll('table')).find((el) => {
                        if (!(el.offsetWidth > 0 && el.offsetHeight > 0)) return false;
                        return Array.from(el.querySelectorAll('th')).some((th) => clean(th.innerText) === 'Financial Year');
                    });
                    const firstCell = table?.querySelector('tbody tr td');
                    return firstCell && clean(firstCell.innerText) !== beforeFy;
                }""",
                arg=before_fy,
                timeout=5_000,
            )
        except Exception:
            page.wait_for_timeout(300)
    return rows


def _append_frequency_table_rows(
    table: Locator,
    rows: list[dict[str, str]],
    seen_fys: set[str],
) -> None:
    body_rows = table.locator("tbody tr")
    for index in range(body_rows.count()):
        cells = [text.strip() for text in body_rows.nth(index).locator("td").all_inner_texts()]
        if len(cells) < 9 or not cells[0] or cells[0] in seen_fys:
            continue
        seen_fys.add(cells[0])
        rows.append(
            {
                "financial_year": cells[0],
                "q1": cells[2],
                "q2": cells[4],
                "q3": cells[6],
                "q4": cells[8],
            }
        )


def _wait_for_search_result_or_filing_button(page: Page, gstin: str) -> None:
    deadline = time.time() + 25
    heading_pattern = re.compile(rf"Search Result based on GSTIN/UIN\s*:\s*{re.escape(gstin)}", re.I)
    while time.time() < deadline:
        try:
            heading = page.get_by_role("heading", name=heading_pattern).first
            if heading.count() and heading.is_visible():
                return
        except Exception:
            pass
        try:
            if _has_show_filing_table_button(page):
                return
        except Exception:
            pass
        page.wait_for_timeout(150)
    raise PlaywrightError("Search result did not render filing controls")


def _has_show_filing_table_button(page: Page) -> bool:
    return bool(
        page.evaluate(
            """() => {
                const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
                const nodes = Array.from(document.querySelectorAll('button,a,input'));
                return nodes.some((el) => {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    const visible = rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
                    return visible && /show filing table/i.test(clean(el.innerText || el.value || el.textContent));
                });
            }"""
        )
    )


def _click_show_filing_table(page: Page) -> None:
    direct = page.locator("#filingTable").first
    try:
        direct.wait_for(state="visible", timeout=10_000)
        direct.scroll_into_view_if_needed(timeout=2_000)
        direct.click(timeout=3_000)
        return
    except Exception:
        pass
    _click_action_by_text(page, "SHOW FILING TABLE", r"show\s+filing\s+table")


def _click_action_by_text(page: Page, label: str, pattern: str) -> None:
    selectors = [
        f"a:has-text('{label}')",
        f"button:has-text('{label}')",
        f"input[value='{label}']",
        f".btn:has-text('{label}')",
        f"[ng-click]:has-text('{label}')",
    ]
    last_error = ""
    for selector in selectors:
        try:
            loc = page.locator(selector).first
            if not loc.count():
                continue
            loc.wait_for(state="visible", timeout=1_500)
            loc.scroll_into_view_if_needed(timeout=2_000)
            loc.click(timeout=3_000)
            return
        except Exception as exc:
            last_error = str(exc)

    clicked = bool(
        page.evaluate(
            """(pattern) => {
                const regex = new RegExp(pattern, 'i');
                const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
                const nodes = Array.from(document.querySelectorAll('a,button,input,.btn,[ng-click]'));
                const target = nodes.find((el) => {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    const visible = rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
                    return visible && regex.test(clean(el.innerText || el.value || el.textContent || el.getAttribute('value')));
                });
                if (!target) return false;
                target.scrollIntoView({ block: 'center', inline: 'center' });
                target.click();
                return true;
            }""",
            pattern,
        )
    )
    if not clicked:
        raise PlaywrightError(f"{label} control not found: {last_error}")


def _click_filing_panel_search(page: Page) -> None:
    selectors = [
        lambda: page.locator("button.srchbtn").first,
        lambda: page.locator("select[name='fin']").first.locator(
            "xpath=following::button[contains(@class, 'srchbtn')][1]"
        ),
        lambda: page.get_by_role("button", name=re.compile(r"^\s*Search\s*$", re.I)).last,
    ]
    last_error = ""
    for make_locator in selectors:
        try:
            loc = make_locator()
            loc.wait_for(state="visible", timeout=5_000)
            loc.scroll_into_view_if_needed(timeout=3_000)
            loc.click(timeout=5_000)
            return
        except Exception as exc:
            last_error = str(exc)
    clicked = bool(
        page.evaluate(
            """() => {
                const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
                const select = document.querySelector("select[name='fin']");
                const nodes = Array.from(document.querySelectorAll('button.srchbtn, button, a, input'));
                const target = nodes.find((el) => {
                    if (!/^search$/i.test(clean(el.innerText || el.value || el.textContent))) return false;
                    return !select || el.compareDocumentPosition(select) & Node.DOCUMENT_POSITION_PRECEDING;
                });
                if (!target) return false;
                target.scrollIntoView({ block: 'center', inline: 'center' });
                target.click();
                return true;
            }"""
        )
    )
    if not clicked:
        raise PlaywrightError(f"Filing table Search button not found: {last_error}")


def _select_filing_fy(fy_select: Locator, label: str, value: str) -> None:
    try:
        fy_select.select_option(value=value)
        return
    except Exception:
        pass
    fy_select.select_option(label=label)


def _wait_for_filing_tables(page: Page, financial_year: str) -> None:
    deadline = time.time() + 12
    patterns = [
        re.compile(r"^\s*Filing details for GSTR3B\s*$", re.I),
        re.compile(r"^\s*Filing details for GSTR-1\/IFF\s*$", re.I),
        re.compile(r"^\s*Filing details for GSTR9\s*$", re.I),
        re.compile(r"^\s*Filing details for GSTR9C\s*$", re.I),
    ]
    while time.time() < deadline:
        for pattern in patterns:
            try:
                heading = page.get_by_role("heading", name=pattern).first
                if heading.count() and heading.is_visible():
                    table = heading.locator("xpath=following::table[1]").first
                    if table.count() and table.locator("tbody tr").count() > 0:
                        if not financial_year or financial_year in (table.inner_text() or ""):
                            return
            except Exception:
                continue
        page.wait_for_timeout(150)


def _extract_filing_rows_for_fy(page: Page, fy: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for return_type, heading_regex in (
        ("GSTR3B", r"^\s*Filing details for GSTR3B\s*$"),
        ("GSTR-1/IFF", r"^\s*Filing details for GSTR-1\/IFF\s*$"),
        ("GSTR9", r"^\s*Filing details for GSTR9\s*$"),
        ("GSTR9C", r"^\s*Filing details for GSTR9C\s*$"),
    ):
        try:
            heading = page.get_by_role("heading", name=re.compile(heading_regex, re.I)).first
            if not heading.count():
                continue
            table = heading.locator("xpath=following::table[1]").first
            table.wait_for(state="visible", timeout=5_000)
            body_rows = table.locator("tbody tr")
            for index in range(body_rows.count()):
                cells = [text.strip() for text in body_rows.nth(index).locator("td").all_inner_texts()]
                if len(cells) < 4:
                    continue
                rows.append(
                    {
                        "return_type": return_type,
                        "financial_year": cells[0] or fy,
                        "tax_period": cells[1],
                        "date_of_filing": cells[2],
                        "status": cells[3],
                    }
                )
        except Exception:
            continue
    return rows
