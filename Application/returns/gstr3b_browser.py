from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Optional

from loguru import logger

from Application.browser_core.portal_health import safe_action
from Application.mdlog import log_md
from Application.returns._dashboard_restore import restore_returns_dashboard_state
from Application.returns._io_context import ReturnIOContext


def _trace_md(message: str) -> None:
    try:
        log_md("info", message)
    except Exception:
        pass


async def _dismiss_sysgen_summary_modal(
    session,
    *,
    timeout_ms: int = 4000,
    watch_seconds: float = 4.5,
    poll_interval_sec: float = 0.25,
) -> bool:
    page = getattr(session, "page", None)
    if not page:
        return False

    modal_selectors = [
        'xpath=//div[contains(@class,"modal") and contains(@class,"in")][.//*[contains(normalize-space(.),"System generated summary for GSTR-3B")]]',
        'xpath=//*[contains(normalize-space(.),"System generated summary for GSTR-3B")]/ancestor::div[contains(@class,"modal")][1]',
    ]
    close_selectors = [
        'xpath=//div[contains(@class,"modal")][.//*[contains(normalize-space(.),"System generated summary for GSTR-3B")]]//*[self::button or self::a][@data-dismiss="modal"]',
        'xpath=//div[contains(@class,"modal")][.//*[contains(normalize-space(.),"System generated summary for GSTR-3B")]]//*[self::button or self::a][contains(normalize-space(.),"CLOSE")]',
        'button:has-text("CLOSE")',
    ]

    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.5, float(watch_seconds))
    dismissed_any = False

    while loop.time() < deadline:
        modal_locator = None
        for selector in modal_selectors:
            try:
                loc = page.locator(selector).first
                if await loc.count() > 0 and await loc.is_visible():
                    modal_locator = loc
                    logger.info(f"[GSTR-3B SYSGEN PDF] Summary modal detected with: {selector}")
                    break
            except Exception:
                continue

        if not modal_locator:
            await asyncio.sleep(poll_interval_sec)
            continue

        close_locator = None
        for selector in close_selectors:
            try:
                loc = page.locator(selector).first
                if await loc.count() > 0 and await loc.is_visible():
                    close_locator = loc
                    break
            except Exception:
                continue

        if not close_locator:
            logger.warning("[GSTR-3B SYSGEN PDF] Summary modal is visible but CLOSE button was not found")
            await asyncio.sleep(poll_interval_sec)
            continue

        try:
            await close_locator.scroll_into_view_if_needed()
        except Exception:
            pass

        try:
            await close_locator.click(timeout=timeout_ms)
        except Exception:
            await page.evaluate('el => el.click()', await close_locator.element_handle())

        dismissed_any = True

        try:
            await modal_locator.wait_for(state="hidden", timeout=timeout_ms)
        except Exception as modal_wait_err:
            logger.debug(f"[GSTR-3B SYSGEN PDF] Summary modal hidden wait fallback: {modal_wait_err}")

        try:
            await page.wait_for_selector(".modal-backdrop", state="detached", timeout=timeout_ms)
        except Exception as backdrop_wait_err:
            logger.debug(f"[GSTR-3B SYSGEN PDF] Summary modal backdrop wait fallback: {backdrop_wait_err}")

        await asyncio.sleep(poll_interval_sec)

    if dismissed_any:
        try:
            await page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception:
            pass
        logger.info("[GSTR-3B SYSGEN PDF] Summary modal dismissal watch completed")

    return dismissed_any


async def download_gstr3b_pdf(session, io_context: ReturnIOContext) -> Optional[str]:
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")

    logger.info("[GSTR-3B PDF] Finding Download button on GSTR-3B card...")

    gstr3b_selectors = [
        'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//button[@data-ng-click="downloadGSTR3Bpdf()"]',
        'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//*[self::button or self::a][@data-ng-click="downloadGSTR3Bpdf()"]',
        'button[data-ng-click="downloadGSTR3Bpdf()"]',
        'a[data-ng-click="downloadGSTR3Bpdf()"]',
        '[data-ng-click="downloadGSTR3Bpdf()"]',
        'xpath=//button[@data-ng-click="downloadGSTR3Bpdf()"]',
        'xpath=//*[@data-ng-click="downloadGSTR3Bpdf()"]',
        'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//button[contains(normalize-space(.),"Download")]',
        'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//*[self::button or self::a][contains(normalize-space(.),"Download")]',
        'div[data-ng-repeat="x in y.returns"]:has-text("GSTR-3B") button:has-text("Download")',
        'div[data-ng-repeat="x in y.returns"]:has-text("GSTR-3B") a:has-text("Download")',
    ]

    async def _wait_for_any_selector(selectors, *, description: str, timeout_sec: float = 8.0) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        while loop.time() < deadline:
            for selector in selectors:
                try:
                    loc = self.page.locator(selector).first
                    if await loc.count() > 0 and await loc.is_visible():
                        logger.info(f"{description} became available with: {selector}")
                        return True
                except Exception:
                    continue
            await asyncio.sleep(0.2)
        return False

    await _wait_for_any_selector(gstr3b_selectors, description="[GSTR-3B PDF] download button", timeout_sec=2.5)

    btn_locator = None
    for selector in gstr3b_selectors:
        try:
            loc = self.page.locator(selector).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.scroll_into_view_if_needed()
                btn_locator = loc
                logger.info(f"[GSTR-3B PDF] Found button with: {selector}")
                break
        except Exception as e:
            logger.debug(f"[GSTR-3B PDF] Selector failed ({selector}): {e}")
            continue

    if not btn_locator:
        raise RuntimeError("GSTR-3B filed PDF is not available on the selected period's GSTR-3B card.")

    target_dir = io_context.nested_download_dir("GSTR3B", self._current_fy)
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        await self.set_browser_download_dir(str(target_dir))
    except Exception as e:
        logger.debug(f"[GSTR-3B PDF] Could not set browser download dir: {e}")

    before_names = set()
    try:
        before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
    except Exception:
        before_names = set()

    filepath = None
    try:
        async with self.page.expect_download(timeout=60000) as download_info:
            try:
                await btn_locator.click(timeout=8000)
            except Exception:
                await self.page.evaluate('el => el.click()', await btn_locator.element_handle())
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

            filename = suggested if suggested else f"gstr3b_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"

            filepath = target_dir / filename

            await io_context.save_playwright_download(download, filepath, download_url)

            if not io_context.validate_download_identity(
                filepath,
                return_type="GSTR3B",
                format_type="pdf",
                expected_period=self._current_period,
                suggested_filename=suggested,
                download_url=download_url,
            ):
                try:
                    filepath.unlink(missing_ok=True)
                except Exception:
                    pass
                raise RuntimeError("Downloaded file failed GSTR-3B identity validation (possible wrong PDF)")

            logger.info(f"[GSTR-3B PDF] Saved and validated: {filepath} ({filepath.stat().st_size} bytes)")

    except Exception as e:
        logger.warning(f"[GSTR-3B PDF] expect_download failed, attempting folder-detect fallback: {e}")
        fallback_file = await io_context.wait_for_new_downloaded_file(
            target_dir=target_dir,
            before_names=before_names,
            suffixes=(".pdf",),
            timeout_sec=25.0,
        )
        if fallback_file and io_context.validate_download_identity(
            fallback_file,
            return_type="GSTR3B",
            format_type="pdf",
            expected_period=self._current_period,
        ):
            filepath = fallback_file
            logger.info(f"[GSTR-3B PDF] Fallback detected and validated: {filepath}")
        else:
            logger.error(f"[GSTR-3B PDF] Download failed: {e}")
            await self._restore_default_download_dir()
            raise RuntimeError(f"GSTR-3B PDF download failed: {e}")

    await self._restore_default_download_dir()
    return str(filepath) if filepath else None


async def download_gstr3b_sysgen_pdf(session, io_context: ReturnIOContext) -> Optional[str]:
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")

    logger.info("[GSTR-3B SYSGEN PDF] Opening GSTR-3B view page...")

    view_selectors = [
        'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//button[contains(.,"VIEW GSTR3B")]',
        'xpath=//div[@data-ng-if="x.return_ty==\'GSTR3B\'"]//*[self::button or self::a][contains(normalize-space(.),"VIEW GSTR3B")]',
        'button:has-text("VIEW GSTR3B")',
        'a:has-text("VIEW GSTR3B")',
        'div[data-ng-repeat="x in y.returns"]:has-text("GSTR-3B") button:has-text("Prepare Online")',
        'div[data-ng-repeat="x in y.returns"]:has-text("GSTR-3B") a:has-text("Prepare Online")',
    ]

    async def _click_first_matching(selectors, *, description: str) -> bool:
        for selector in selectors:
            try:
                loc = self.page.locator(selector).first
                if await loc.count() > 0 and await loc.is_visible():
                    await loc.scroll_into_view_if_needed()
                    try:
                        await loc.click(timeout=8000)
                    except Exception:
                        await self.page.evaluate('el => el.click()', await loc.element_handle())
                    logger.info(f"{description} found button with: {selector}")
                    return True
            except Exception as e:
                logger.debug(f"{description} selector failed ({selector}): {e}")
        return False

    async def _restore_dashboard_for_retry() -> None:
        await self.navigate_to_returns(force_full=True)
        await self.set_period_and_search(self._current_fy, self._current_quarter, self._current_period_label)

    async def _prime_view_state() -> bool:
        if await _wait_for_any_selector(view_selectors, description="[GSTR-3B SYSGEN PDF] VIEW", timeout_sec=3.0):
            return True
        logger.info("[GSTR-3B SYSGEN PDF] VIEW button not ready yet; forcing dashboard/search refresh")
        await _restore_dashboard_for_retry()
        return await _wait_for_any_selector(
            view_selectors,
            description="[GSTR-3B SYSGEN PDF] VIEW after refresh",
            timeout_sec=8.0,
        )

    async def _wait_for_any_selector(selectors, *, description: str, timeout_sec: float = 8.0) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        while loop.time() < deadline:
            for selector in selectors:
                try:
                    loc = self.page.locator(selector).first
                    if await loc.count() > 0 and await loc.is_visible():
                        logger.info(f"{description} became available with: {selector}")
                        return True
                except Exception:
                    continue
            await asyncio.sleep(0.2)
        return False

    view_ready = await _prime_view_state()
    if not view_ready:
        logger.info("[GSTR-3B SYSGEN PDF] VIEW button still not ready; restoring searched dashboard state once more")
        try:
            await restore_returns_dashboard_state(self, history_steps=1, require_cards=True)
        except Exception as restore_err:
            logger.debug(f"[GSTR-3B SYSGEN PDF] Pre-view restore fallback failed: {restore_err}")
            await _restore_dashboard_for_retry()
        view_ready = await _wait_for_any_selector(
            view_selectors,
            description="[GSTR-3B SYSGEN PDF] VIEW after full restore",
            timeout_sec=8.0,
        )

    view_clicked = await safe_action(
        self,
        lambda: _click_first_matching(view_selectors, description="[GSTR-3B SYSGEN PDF] VIEW"),
        label="gstr3b view click",
        retries=2,
        settle_timeout_ms=8000,
        before_retry=_restore_dashboard_for_retry,
    )

    if not view_clicked and view_ready:
        logger.info("[GSTR-3B SYSGEN PDF] VIEW button became visible but click failed; forcing one final dashboard refresh")
        await _restore_dashboard_for_retry()
        await _wait_for_any_selector(
            view_selectors,
            description="[GSTR-3B SYSGEN PDF] VIEW final retry",
            timeout_sec=6.0,
        )
        view_clicked = await _click_first_matching(
            view_selectors,
            description="[GSTR-3B SYSGEN PDF] VIEW final retry",
        )

    if not view_clicked:
        raise RuntimeError("Could not open the selected GSTR-3B card using View GSTR3B or Prepare Online.")

    try:
        logger.info(f"[GSTR-3B SYSGEN PDF][TRACE] pre_view_click url={self.page.url}")
        _trace_md(f"[GSTR-3B SYSGEN PDF][TRACE] pre_view_click url={self.page.url}")

        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=4000)
        except Exception as e:
            logger.debug(f"[GSTR-3B SYSGEN PDF] View page domcontentloaded fallback: {e}")
            try:
                await self.page.wait_for_load_state("networkidle", timeout=4000)
            except Exception:
                pass
        logger.info(f"[GSTR-3B SYSGEN PDF][TRACE] post_view_click url={self.page.url}")
        _trace_md(f"[GSTR-3B SYSGEN PDF][TRACE] post_view_click url={self.page.url}")

        await _dismiss_sysgen_summary_modal(self, watch_seconds=5.0)

        logger.info("[GSTR-3B SYSGEN PDF] Looking for SYSTEM GENERATED GSTR-3B link...")

        sysgen_selectors = [
            'a:has-text("SYSTEM GENERATED GSTR-3B")',
            'text="SYSTEM GENERATED GSTR-3B"',
            'xpath=//*[contains(normalize-space(.),"SYSTEM GENERATED GSTR-3B")]',
        ]

        await _wait_for_any_selector(sysgen_selectors, description="[GSTR-3B SYSGEN PDF] Sysgen link", timeout_sec=8.0)

        sysgen_locator = None
        for selector in sysgen_selectors:
            try:
                loc = self.page.locator(selector).first
                if await loc.count() > 0 and await loc.is_visible():
                    await loc.scroll_into_view_if_needed()
                    sysgen_locator = loc
                    logger.info(f"[GSTR-3B SYSGEN PDF] Found link with: {selector}")
                    break
            except Exception as e:
                logger.debug(f"[GSTR-3B SYSGEN PDF] SYSGEN selector failed ({selector}): {e}")
                continue

        if not sysgen_locator:
            raise RuntimeError("Could not find SYSTEM GENERATED GSTR-3B link")

        await _dismiss_sysgen_summary_modal(self, watch_seconds=2.5)

        filepath = None
        target_dir = io_context.nested_download_dir("GSTR3B", self._current_fy)
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            await self.set_browser_download_dir(str(target_dir))
        except Exception as e:
            logger.debug(f"[GSTR-3B SYSGEN PDF] Could not set browser download dir: {e}")

        before_names = set()
        try:
            before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
        except Exception:
            before_names = set()

        logger.info(f"[GSTR-3B SYSGEN PDF][TRACE] pre_expect_download url={self.page.url}")
        _trace_md(f"[GSTR-3B SYSGEN PDF][TRACE] pre_expect_download url={self.page.url}")
        try:
            async with self.page.expect_download(timeout=60000) as download_info:
                try:
                    logger.info("[GSTR-3B SYSGEN PDF][TRACE] sysgen_click_attempt method=normal")
                    _trace_md("[GSTR-3B SYSGEN PDF][TRACE] sysgen_click_attempt method=normal")
                    await sysgen_locator.click(timeout=10000)
                except Exception:
                    logger.info("[GSTR-3B SYSGEN PDF][TRACE] sysgen_click_attempt method=js_fallback")
                    _trace_md("[GSTR-3B SYSGEN PDF][TRACE] sysgen_click_attempt method=js_fallback")
                    await self.page.evaluate('el => el.click()', await sysgen_locator.element_handle())
                logger.info("[GSTR-3B SYSGEN PDF][TRACE] sysgen_click_done awaiting_download_event")
                _trace_md("[GSTR-3B SYSGEN PDF][TRACE] sysgen_click_done awaiting_download_event")
                download = await download_info.value
                logger.info("[GSTR-3B SYSGEN PDF][TRACE] download_event_received")
                _trace_md("[GSTR-3B SYSGEN PDF][TRACE] download_event_received")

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

                logger.info(
                    f"[GSTR-3B SYSGEN PDF][TRACE] download_meta suggested={suggested if suggested else 'None'} url={download_url if download_url else 'None'}"
                )
                _trace_md(
                    f"[GSTR-3B SYSGEN PDF][TRACE] download_meta suggested={suggested if suggested else 'None'} url={download_url if download_url else 'None'}"
                )

                filename = suggested if suggested else f"gstr3b_sysgen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
                filepath = target_dir / filename

                await io_context.save_playwright_download(download, filepath, download_url)

                if not io_context.validate_download_identity(
                    filepath,
                    return_type="GSTR3B",
                    format_type="sysgen_pdf",
                    expected_period=self._current_period,
                    suggested_filename=suggested,
                    download_url=download_url,
                ):
                    try:
                        filepath.unlink(missing_ok=True)
                    except Exception:
                        pass
                    raise RuntimeError("Downloaded file failed GSTR-3B Sysgen identity validation")

                logger.info(f"[GSTR-3B SYSGEN PDF] Saved and validated: {filepath} ({filepath.stat().st_size} bytes)")
        except Exception as download_error:
            logger.warning(f"[GSTR-3B SYSGEN PDF] expect_download failed, attempting folder-detect fallback: {download_error}")
            fallback_file = await io_context.wait_for_new_downloaded_file(
                target_dir=target_dir,
                before_names=before_names,
                suffixes=(".pdf",),
                timeout_sec=25.0,
            )
            if fallback_file and io_context.validate_download_identity(
                fallback_file,
                return_type="GSTR3B",
                format_type="sysgen_pdf",
                expected_period=self._current_period,
            ):
                filepath = fallback_file
                logger.info(f"[GSTR-3B SYSGEN PDF] Fallback detected and validated: {filepath}")
            else:
                raise download_error

        return str(filepath) if filepath else None

    except Exception as e:
        logger.error(f"[GSTR-3B SYSGEN PDF] Download failed: {e}")
        logger.error(f"[GSTR-3B SYSGEN PDF][TRACE] exception url={self.page.url if self.page else 'None'}")
        _trace_md(f"[GSTR-3B SYSGEN PDF][TRACE] exception url={self.page.url if self.page else 'None'} err={e}")
        raise RuntimeError(f"GSTR-3B Sysgen PDF download failed: {e}")
    finally:
        try:
            # Navigate directly to the dashboard — history.go(-1) overshoots on the
            # AngularJS SPA and can land on www.gst.gov.in instead of the dashboard.
            await restore_returns_dashboard_state(self, history_steps=1)
        except Exception as nav_err:
            logger.debug(f"[GSTR-3B SYSGEN PDF] Back navigation skipped/failed: {nav_err}")
        await self._restore_default_download_dir()
