from __future__ import annotations

import asyncio
from typing import Optional

from loguru import logger

from Application.business_rules.period_rules import month_number_to_full_name, period_to_fy
from Application.returns._io_context import ReturnIOContext


async def navigate_to_tds_tcs_credit_received(session, *, force_full: bool = False) -> bool:
    """Navigate to the TDS and TCS credit received page via the portal menu flow."""
    from Application.browser_core.navigateto import NavigationHelper

    nav = NavigationHelper(session)
    success, message = await nav.navigate_to_page(
        "tds_tcs_credit_received",
        force_full=force_full,
    )
    if not success:
        raise RuntimeError(f"Navigation to TDS and TCS credit received failed: {message}")
    return True


async def open_tds_tcs_credit_received(session, *, force_full: bool = False) -> bool:
    """Backward-friendly alias for the TDS and TCS credit received navigation flow."""
    return await navigate_to_tds_tcs_credit_received(session, force_full=force_full)


def _normalize_text(value: str) -> str:
    return " ".join(str(value or "").split())


async def _wait_for_any_selector(page, selectors: list[str], *, timeout_sec: float = 8.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.1, float(timeout_sec))
    while loop.time() < deadline:
        for selector in selectors:
            try:
                loc = page.locator(selector).first
                if await loc.count() > 0 and await loc.is_visible():
                    return True
            except Exception:
                continue
        await asyncio.sleep(0.25)
    return False


async def _click_first_matching(page, selectors: list[str], *, description: str) -> bool:
    for selector in selectors:
        try:
            loc = page.locator(selector).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.scroll_into_view_if_needed()
                try:
                    await loc.click(timeout=8000)
                except Exception:
                    await page.evaluate("el => el.click()", await loc.element_handle())
                logger.info(f"{description} clicked with: {selector}")
                return True
        except Exception as exc:
            logger.debug(f"{description} selector failed ({selector}): {exc}")
    return False


async def _select_option_by_candidates(page, selector: str, candidates: list[str], *, description: str) -> bool:
    tokens = [str(candidate or "").strip().lower() for candidate in candidates if str(candidate or "").strip()]
    if not tokens:
        return False

    for candidate in candidates:
        if not candidate:
            continue
        for kwargs in ({"label": candidate}, {"value": candidate}):
            try:
                await page.select_option(selector, timeout=5000, **kwargs)
                logger.info(f"{description} set via {kwargs}")
                return True
            except Exception as exc:
                logger.debug(f"{description} failed with {kwargs}: {exc}")

    try:
        options = await page.eval_on_selector_all(
            selector,
            "els => els.map(el => ({ value: (el.value || '').trim(), label: (el.textContent || '').trim() }))",
        )
    except Exception:
        options = []

    for option in options or []:
        merged = _normalize_text(f"{option.get('value', '')} {option.get('label', '')}").lower()
        if not merged:
            continue
        if any(token in merged for token in tokens):
            try:
                await page.select_option(selector, value=option.get("value", ""))
                logger.info(f"{description} set from option list: {option.get('label', '') or option.get('value', '')}")
                return True
            except Exception as exc:
                logger.debug(f"{description} option list selection failed: {exc}")
                continue

    return False


def _period_to_fy_and_month(period: str) -> tuple[str, int, str]:
    token = str(period or "").strip()
    if len(token) != 6 or not token.isdigit():
        raise ValueError(f"Invalid browser period token: {period}")
    month = int(token[:2])
    fy = period_to_fy(token)
    month_name = month_number_to_full_name(month)
    return fy, month, month_name


async def _search_tds_tcs_period(session, financial_year: str, month_name: str) -> None:
    page = session.page
    if not page:
        raise RuntimeError("Browser page is not available")

    fy_selectors = ['select[name="finyr"]', 'select[name="financial_year"]', 'select:nth-of-type(1)']
    month_selectors = ['select[name="mon"]', 'select[name="month"]', 'select:nth-of-type(2)']
    search_selectors = [
        'button:has-text("Search")',
        'input[type="submit"][value*="Search"]',
        'button[type="submit"]',
    ]

    fy_set = False
    for selector in fy_selectors:
        try:
            fy_set = await _select_option_by_candidates(
                page,
                selector,
                [financial_year, financial_year.replace("-", " - "), financial_year.replace("-", "")],
                description=f"[TDS/TCS] FY selector {selector}",
            )
            if fy_set:
                break
        except Exception:
            continue
    if not fy_set:
        raise RuntimeError(f"Could not set Financial Year to: {financial_year}")

    month_set = False
    for selector in month_selectors:
        try:
            month_set = await _select_option_by_candidates(
                page,
                selector,
                [month_name, month_name[:3], month_name.lower(), month_name.upper()],
                description=f"[TDS/TCS] Month selector {selector}",
            )
            if month_set:
                break
        except Exception:
            continue
    if not month_set:
        raise RuntimeError(f"Could not set month to: {month_name}")

    search_clicked = await _click_first_matching(page, search_selectors, description="[TDS/TCS] Search")
    if not search_clicked:
        raise RuntimeError("Could not find Search button on TDS/TCS page")

    try:
        await page.wait_for_load_state("networkidle", timeout=8000)
    except Exception as net_err:
        logger.debug(f"[TDS/TCS] Search networkidle fallback: {net_err}")
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=4000)
        except Exception as dom_err:
            logger.debug(f"[TDS/TCS] Search domcontentloaded fallback: {dom_err}")

    if not await _wait_for_any_selector(
        page,
        [
            'button:has-text("DOWNLOAD")',
            'button:has-text("Prepare Online")',
            'button:has-text("Prepare Offline")',
            'button:has-text("VIEW")',
        ],
        timeout_sec=10.0,
    ):
        body = await page.text_content("body")
        if "status - filed" not in _normalize_text(body).lower() and "prepare online" not in _normalize_text(body).lower():
            raise RuntimeError("TDS/TCS search completed but no filing status was found")


async def _is_filed_tds_tcs_result(page) -> bool:
    filed_selectors = [
        'button:has-text("DOWNLOAD")',
        'a:has-text("DOWNLOAD")',
        '//button[contains(normalize-space(.),"DOWNLOAD")]',
        '//a[contains(normalize-space(.),"DOWNLOAD")]',
    ]
    prepare_selectors = [
        'button:has-text("Prepare Online")',
        'button:has-text("Prepare Offline")',
        'a:has-text("Prepare Online")',
        'a:has-text("Prepare Offline")',
    ]

    if await _wait_for_any_selector(page, filed_selectors, timeout_sec=1.5):
        return True
    if await _wait_for_any_selector(page, prepare_selectors, timeout_sec=1.5):
        return False

    try:
        body = await page.text_content("body")
    except Exception:
        body = ""
    normalized = _normalize_text(body).lower()
    if "status - filed" in normalized or "status filed" in normalized:
        return True
    if "prepare online" in normalized or "prepare offline" in normalized:
        return False
    return False


async def _return_to_tds_search(session) -> None:
    page = getattr(session, "page", None)
    if not page:
        return

    back_selectors = [
        'button:has-text("Back")',
        'button:has-text("BACK")',
        'a:has-text("Back")',
        'a:has-text("BACK")',
        'xpath=//button[contains(normalize-space(.),"Back")]',
        'xpath=//a[contains(normalize-space(.),"Back")]',
    ]

    await _click_first_matching(page, back_selectors, description="[TDS/TCS] Back")
    try:
        await page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:
        pass

    current_url = str(getattr(page, "url", "") or "").lower()
    if "comptds" in current_url and "offlinedownload" not in current_url:
        return

    logger.info("[TDS/TCS] Restoring search page through menu navigation")
    await navigate_to_tds_tcs_credit_received(session, force_full=True)


async def download_tds_tcs_credit_received_pdf(session, io_context: ReturnIOContext) -> Optional[str]:
    """Download the filed TDS/TCS credit received PDF for the currently selected period."""
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")
    if io_context is None:
        raise RuntimeError("ReturnIOContext is required for TDS/TCS browser downloads")

    period = str(getattr(self, "_current_period", "") or "").strip()
    if not period:
        raise RuntimeError("Current period state is required before downloading TDS/TCS")

    financial_year = str(getattr(self, "_current_fy", "") or "").strip() or period_to_fy(period)
    setattr(self, "_current_fy", financial_year)
    _, _, month_name = _period_to_fy_and_month(period)

    try:
        current_url = str(getattr(self.page, "url", "") or "").lower()
        if "comptds" not in current_url or "offlinedownload" in current_url:
            await navigate_to_tds_tcs_credit_received(self, force_full=True)

        await _search_tds_tcs_period(self, financial_year, month_name)

        is_filed = await _is_filed_tds_tcs_result(self.page)
        if not is_filed:
            logger.info(f"[TDS/TCS PDF] {period} is not filed; skipping download")
            return None

        download_selectors = [
            'button:has-text("DOWNLOAD")',
            'a:has-text("DOWNLOAD")',
            '//button[contains(normalize-space(.),"DOWNLOAD")]',
            '//a[contains(normalize-space(.),"DOWNLOAD")]',
        ]
        if not await _click_first_matching(self.page, download_selectors, description="[TDS/TCS] DOWNLOAD"):
            raise RuntimeError("Could not find DOWNLOAD button on TDS/TCS search result")

        try:
            await self.page.wait_for_load_state("networkidle", timeout=8000)
        except Exception as net_err:
            logger.debug(f"[TDS/TCS] Offline download page networkidle fallback: {net_err}")

        pdf_selectors = [
            'button:has-text("Download TDS and TCS credit received Details (PDF)")',
            'button:has-text("Details (PDF)")',
            'button:has-text("(PDF)")',
            'button:has-text("PDF")',
            'xpath=//button[contains(normalize-space(.),"Details (PDF)")]',
            'xpath=//button[contains(normalize-space(.),"PDF")]',
        ]

        target_dir = io_context.nested_download_dir("GSTR2X", financial_year)
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            await self.set_browser_download_dir(str(target_dir))
        except Exception as e:
            logger.debug(f"[TDS/TCS PDF] Could not set browser download dir: {e}")

        before_names = set()
        try:
            before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
        except Exception:
            before_names = set()

        filepath = None
        try:
            async with self.page.expect_download(timeout=60000) as download_info:
                if not await _click_first_matching(self.page, pdf_selectors, description="[TDS/TCS] PDF download"):
                    raise RuntimeError("Could not find PDF download button on TDS/TCS offlinedownload page")
                download = await download_info.value

                suggested = None
                download_url = None
                try:
                    suggested = download.suggested_filename
                except Exception:
                    pass
                try:
                    download_url = download.url
                except Exception:
                    pass

                filename = suggested if suggested else f"tds_tcs_credit_received_{period}.pdf"
                filepath = target_dir / filename

                await io_context.save_playwright_download(download, filepath, download_url)

                if not io_context.validate_download_identity(
                    filepath,
                    return_type="GSTR2X",
                    format_type="pdf",
                    expected_period=period,
                    suggested_filename=suggested,
                    download_url=download_url,
                ):
                    try:
                        filepath.unlink(missing_ok=True)
                    except Exception:
                        pass
                    raise RuntimeError("Downloaded file failed TDS/TCS identity validation")

                logger.info(f"[TDS/TCS PDF] Saved and validated: {filepath} ({filepath.stat().st_size} bytes)")
        except Exception as e:
            logger.warning(f"[TDS/TCS PDF] expect_download failed, attempting folder-detect fallback: {e}")
            fallback_file = await io_context.wait_for_new_downloaded_file(
                target_dir=target_dir,
                before_names=before_names,
                suffixes=(".pdf",),
                timeout_sec=25.0,
            )
            if fallback_file and io_context.validate_download_identity(
                fallback_file,
                return_type="GSTR2X",
                format_type="pdf",
                expected_period=period,
            ):
                filepath = fallback_file
                logger.info(f"[TDS/TCS PDF] Fallback detected and validated: {filepath}")
            else:
                raise RuntimeError(f"TDS/TCS PDF download failed: {e}")

        return str(filepath) if filepath else None
    finally:
        try:
            if not asyncio.current_task().cancelling():
                await _return_to_tds_search(self)
        except Exception as nav_err:
            logger.debug(f"[TDS/TCS PDF] Search-page restore failed: {nav_err}")
        try:
            await asyncio.wait_for(self._restore_default_download_dir(), timeout=5.0)
        except Exception as exc: raise RuntimeError("Could not restore the browser download location.") from exc
