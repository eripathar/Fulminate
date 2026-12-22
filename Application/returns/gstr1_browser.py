from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger

from Application.browser_core.portal_health import safe_action
from Application.returns._dashboard_restore import restore_returns_dashboard_state
from Application.returns._io_context import ReturnIOContext


async def download_gstr1_pdf(session, io_context: ReturnIOContext) -> Optional[str]:
    """Download GSTR-1 PDF for the currently selected period on the Returns Dashboard."""
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")

    logger.info("[GSTR-1 PDF] Step 1: Clicking VIEW on GSTR-1 card...")

    gstr1_view_selectors = [
        '//text()[contains(., "GSTR1")]/ancestor::div[contains(@class,"card") or contains(@class,"rtn")]//button[contains(text(), "VIEW") and not(contains(text(), "SUMMARY"))]',
        '//text()[contains(., "Details of outward supplies")]/ancestor::div[1]//button[contains(text(), "VIEW")]',
        '//button[contains(text(), "VIEW") and not(contains(text(), "SUMMARY"))]',
    ]

    summary_selectors = [
        'button:has-text("VIEW SUMMARY")',
        '//button[contains(., "VIEW SUMMARY")]',
        '//button[contains(., "View Summary")]',
    ]

    async def _click_first_matching(selectors, *, description: str) -> bool:
        for selector in selectors:
            try:
                locator = self.page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    await locator.scroll_into_view_if_needed()
                    await asyncio.sleep(0.3)
                    try:
                        await locator.click(timeout=2000)
                    except Exception:
                        await self.page.evaluate("el => el.click()", await locator.element_handle())
                    logger.info(f"{description} clicked with: {selector}")
                    return True
            except Exception as e:
                logger.debug(f"{description} selector failed ({selector}): {e}")
                continue
        return False

    async def _restore_dashboard_for_retry() -> None:
        await self.navigate_to_returns(force_full=True)
        await self.set_period_and_search(self._current_fy, self._current_quarter, self._current_period_label)

    async def _restore_summary_for_retry() -> None:
        await _restore_dashboard_for_retry()
        if not await _click_first_matching(gstr1_view_selectors, description="[GSTR-1 PDF] VIEW retry"):
            raise RuntimeError("Could not reopen GSTR-1 details page during retry")

    async def _wait_for_any_selector(selectors, *, description: str, timeout_sec: float = 8.0) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        while loop.time() < deadline:
            for selector in selectors:
                try:
                    locator = self.page.locator(selector).first
                    if await locator.count() > 0 and await locator.is_visible():
                        logger.info(f"{description} became available with: {selector}")
                        return True
                except Exception:
                    continue
            await asyncio.sleep(0.25)
        return False

    async def _page_body_contains(text: str) -> bool:
        try:
            body = await self.page.text_content("body")
        except Exception:
            return False
        return str(text or "").strip().lower() in str(body or "").lower()

    await _wait_for_any_selector(gstr1_view_selectors, description="[GSTR-1 PDF] VIEW", timeout_sec=2.5)

    view_clicked = await safe_action(
        self,
        lambda: _click_first_matching(gstr1_view_selectors, description="[GSTR-1 PDF] VIEW"),
        label="gstr1 view click",
        retries=2,
        settle_timeout_ms=8000,
        before_retry=_restore_dashboard_for_retry,
    )

    if not view_clicked:
        raise RuntimeError("Could not find GSTR-1 VIEW button on Returns Dashboard")

    direct_filed_pdf_selectors = [
        'button:has-text("DOWNLOAD FILED (PDF)")',
        'a:has-text("DOWNLOAD FILED (PDF)")',
        '//button[contains(normalize-space(.), "DOWNLOAD FILED (PDF)")]',
        '//a[contains(normalize-space(.), "DOWNLOAD FILED (PDF)")]',
    ]
    direct_summary_pdf_selectors = [
        'button:has-text("DOWNLOAD SUMMARY (PDF)")',
        'a:has-text("DOWNLOAD SUMMARY (PDF)")',
        'input[type="button"][value*="DOWNLOAD SUMMARY"]',
        'input[type="submit"][value*="DOWNLOAD SUMMARY"]',
        'xpath=//*[self::button or self::a][contains(translate(normalize-space(.), "abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"), "DOWNLOAD SUMMARY") and contains(translate(normalize-space(.), "abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"), "PDF")]',
        'xpath=//input[contains(translate(@value, "abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"), "DOWNLOAD SUMMARY") and contains(translate(@value, "abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"), "PDF")]',
    ]

    is_nil_return = await _page_body_contains("File Nil GSTR-1")
    has_direct_filed_pdf = await _wait_for_any_selector(
        direct_filed_pdf_selectors,
        description="[GSTR-1 PDF] direct filed PDF button",
        timeout_sec=2.0,
    )

    restore_history_steps = 2
    missing_pdf_message = "Could not find DOWNLOAD (PDF) button on GSTR-1 summary page"

    if is_nil_return and has_direct_filed_pdf:
        logger.info("[GSTR-1 PDF] Nil return detected; using direct DOWNLOAD FILED (PDF) flow")
        pdf_btn_selectors = direct_filed_pdf_selectors
        restore_history_steps = 1
        missing_pdf_message = "Could not find DOWNLOAD FILED (PDF) button on nil GSTR-1 page"
    else:
        logger.info("[GSTR-1 PDF] Step 2: Clicking VIEW SUMMARY...")

        summary_ready_selectors = [
            'button[data-ng-click*="genratepdfNew"]',
            'a[data-ng-click*="genratepdfNew"]',
            'xpath=//*[@data-ng-click and contains(translate(@data-ng-click, "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "genratepdfnew") and (self::button or self::a)]',
            '//button[contains(@data-ng-click, "genratepdfNew")]',
            '//a[contains(@data-ng-click, "genratepdfNew")]',
            'button:has-text("DOWNLOAD")',
            'a:has-text("DOWNLOAD")',
            '//button[contains(text(), "DOWNLOAD") and contains(text(), "PDF")]',
            '//a[contains(text(), "DOWNLOAD") and contains(text(), "PDF")]',
            '//button[contains(text(), "Download")]',
            '//a[contains(text(), "Download")]',
        ]

        summary_clicked = await safe_action(
            self,
            lambda: _click_first_matching(summary_selectors, description="[GSTR-1 PDF] VIEW SUMMARY"),
            label="gstr1 view summary click",
            retries=3,
            settle_timeout_ms=8000,
            before_retry=_restore_summary_for_retry,
        )

        if not summary_clicked:
            has_direct_summary_pdf = await _wait_for_any_selector(
                direct_summary_pdf_selectors,
                description="[GSTR-1 PDF] direct summary PDF button",
                timeout_sec=3.0,
            )
            if not has_direct_summary_pdf:
                try:
                    await restore_returns_dashboard_state(self, history_steps=1)
                except Exception as restore_err:
                    logger.warning(f"[GSTR-1 PDF] Cleanup after missing VIEW SUMMARY failed: {restore_err}")
                raise RuntimeError("Could not find VIEW SUMMARY or DOWNLOAD SUMMARY (PDF) button on GSTR-1 page")

            logger.info("[GSTR-1 PDF] VIEW SUMMARY unavailable; using direct DOWNLOAD SUMMARY (PDF) flow")
            pdf_btn_selectors = direct_summary_pdf_selectors
            restore_history_steps = 1
            missing_pdf_message = "Could not find DOWNLOAD SUMMARY (PDF) button on GSTR-1 page"
        else:
            logger.info("[GSTR-1 PDF] Step 3: Clicking DOWNLOAD (PDF)...")
            pdf_btn_selectors = summary_ready_selectors

    await _wait_for_any_selector(pdf_btn_selectors, description="[GSTR-1 PDF] PDF button", timeout_sec=8.0)

    pdf_locator = None
    for selector in pdf_btn_selectors:
        try:
            loc = self.page.locator(selector).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.scroll_into_view_if_needed()
                pdf_locator = loc
                logger.info(f"[GSTR-1 PDF] Found PDF button with: {selector}")
                break
        except Exception as e:
            logger.debug(f"[GSTR-1 PDF] PDF button selector failed ({selector}): {e}")
            continue

    if not pdf_locator:
        try:
            await restore_returns_dashboard_state(self, history_steps=restore_history_steps)
        except Exception as restore_err:
            logger.warning(f"[GSTR-1 PDF] Cleanup after missing PDF button failed: {restore_err}")
        raise RuntimeError(missing_pdf_message)

    target_dir = io_context.nested_download_dir("GSTR1", self._current_fy)
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        await self.set_browser_download_dir(str(target_dir))
    except Exception as e:
        logger.debug(f"[GSTR-1 PDF] Could not set browser download dir: {e}")

    before_names = set()
    try:
        before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
    except Exception:
        before_names = set()

    filepath = None
    try:
        async with self.page.expect_download(timeout=60000) as download_info:
            try:
                await pdf_locator.click(timeout=8000)
            except Exception:
                await self.page.evaluate("el => el.click()", await pdf_locator.element_handle())
            download = await download_info.value

            suggested = None
            try:
                suggested = download.suggested_filename
            except Exception:
                pass
            download_url = None
            try:
                download_url = download.url
            except Exception:
                pass

            if suggested:
                filename = suggested
            else:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = f"gstr1_{timestamp}.pdf"

            filepath = target_dir / filename

            await io_context.save_playwright_download(download, filepath, download_url)
            if not io_context.validate_download_identity(
                filepath,
                return_type="GSTR1",
                format_type="pdf",
                expected_period=self._current_period,
                suggested_filename=suggested,
                download_url=download_url,
            ):
                try:
                    filepath.unlink(missing_ok=True)
                except Exception:
                    pass
                raise RuntimeError("Downloaded file failed GSTR-1 identity validation")

            logger.info(f"[GSTR-1 PDF] Saved and validated: {filepath} ({filepath.stat().st_size} bytes)")

    except Exception as e:
        logger.warning(f"[GSTR-1 PDF] expect_download failed, attempting folder-detect fallback: {e}")

        fallback_file = await io_context.wait_for_new_downloaded_file(
            target_dir=target_dir,
            before_names=before_names,
            suffixes=(".pdf",),
            timeout_sec=25.0,
        )
        if fallback_file and io_context.validate_download_identity(
            fallback_file,
            return_type="GSTR1",
            format_type="pdf",
            expected_period=self._current_period,
        ):
            filepath = fallback_file
            logger.info(f"[GSTR-1 PDF] Fallback detected and validated: {filepath}")
        else:
            logger.error(f"[GSTR-1 PDF] Download failed: {e}")
            try:
                await restore_returns_dashboard_state(self, history_steps=restore_history_steps)
            except Exception as restore_err:
                logger.warning(f"[GSTR-1 PDF] Cleanup after download failure failed: {restore_err}")
            await self._restore_default_download_dir()
            raise RuntimeError(f"GSTR-1 PDF download failed: {e}")

    logger.info("[GSTR-1 PDF] Navigating back to Returns Dashboard...")
    try:
        await restore_returns_dashboard_state(self, history_steps=restore_history_steps)
    except Exception as e:
        logger.warning(f"[GSTR-1 PDF] Back navigation issue: {e}")

    await self._restore_default_download_dir()

    return str(filepath) if filepath else None
