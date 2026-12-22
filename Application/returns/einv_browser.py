from __future__ import annotations

import asyncio
from datetime import datetime
from typing import List

from loguru import logger

from Application.browser_core.portal_health import safe_action
from Application.returns._dashboard_restore import restore_returns_dashboard_state
from Application.returns._io_context import ReturnIOContext


def _build_einv_filename(session, suggested_filename: str | None = None) -> str:
    gstin = str(getattr(session, "gstin", "") or "").strip().upper()
    period = str(getattr(session, "_current_period", "") or "").strip()
    download_date = datetime.now().strftime("%d%m%Y")

    suffix = ".xlsx"
    suggested = str(suggested_filename or "").strip().lower()
    if suggested.endswith(".xls"):
        suffix = ".xls"

    if not gstin:
        gstin = "UNKNOWNGSTIN"
    if not period:
        period = "UNKNOWNPERIOD"

    return f"EINV_{gstin}_{period}_{download_date}{suffix}"


async def download_einv_excel(session, io_context: ReturnIOContext) -> List[str]:
    """Download E-Invoice Excel details for the currently selected period."""
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")

    gstr1_view_selectors = [
        '//text()[contains(., "GSTR1")]/ancestor::div[contains(@class,"card") or contains(@class,"rtn")]//button[contains(text(), "VIEW") and not(contains(text(), "SUMMARY"))]',
        '//text()[contains(., "Details of outward supplies")]/ancestor::div[1]//button[contains(text(), "VIEW")]',
        '//button[contains(text(), "VIEW") and not(contains(text(), "SUMMARY"))]',
    ]

    einv_download_selectors = [
        'button:has-text("DOWNLOAD DETAILS FROM E-INVOICES (EXCEL)")',
        'a:has-text("DOWNLOAD DETAILS FROM E-INVOICES (EXCEL)")',
        'button:has-text("DOWNLOAD DETAILS FROM E-INVOICES")',
        'a:has-text("DOWNLOAD DETAILS FROM E-INVOICES")',
        '//button[contains(normalize-space(.), "DOWNLOAD DETAILS FROM E-INVOICES")]',
        '//a[contains(normalize-space(.), "DOWNLOAD DETAILS FROM E-INVOICES")]',
    ]

    async def _click_first_matching(selectors, *, description: str) -> bool:
        for selector in selectors:
            try:
                locator = self.page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    await locator.scroll_into_view_if_needed()
                    await asyncio.sleep(0.2)
                    try:
                        await locator.click(timeout=3000)
                    except Exception:
                        await self.page.evaluate("el => el.click()", await locator.element_handle())
                    logger.info(f"{description} clicked with: {selector}")
                    return True
            except Exception as exc:
                logger.debug(f"{description} selector failed ({selector}): {exc}")
        return False

    async def _restore_dashboard_for_retry() -> None:
        await self.navigate_to_returns(force_full=True)
        await self.set_period_and_search(self._current_fy, self._current_quarter, self._current_period_label)

    async def _wait_for_any_selector(selectors, *, timeout_sec: float = 8.0) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        while loop.time() < deadline:
            for selector in selectors:
                try:
                    locator = self.page.locator(selector).first
                    if await locator.count() > 0 and await locator.is_visible():
                        return True
                except Exception:
                    continue
            await asyncio.sleep(0.25)
        return False

    async def _find_download_locator():
        for selector in einv_download_selectors:
            try:
                locator = self.page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    await locator.scroll_into_view_if_needed()
                    return locator
            except Exception:
                continue
        return None

    view_clicked = await safe_action(
        self,
        lambda: _click_first_matching(gstr1_view_selectors, description="[EINV] VIEW"),
        label="einv gstr1 view click",
        retries=2,
        settle_timeout_ms=8000,
        before_retry=_restore_dashboard_for_retry,
    )
    if not view_clicked:
        raise RuntimeError("Could not find GSTR-1 VIEW button on Returns Dashboard")

    await _wait_for_any_selector(einv_download_selectors, timeout_sec=8.0)
    download_locator = await _find_download_locator()
    if not download_locator:
        try:
            await restore_returns_dashboard_state(self, history_steps=1)
        except Exception as restore_err:
            logger.warning(f"[EINV] Cleanup after missing button failed: {restore_err}")
        raise RuntimeError("E-Invoice button not available for this period")

    try:
        if await download_locator.is_disabled():
            try:
                await restore_returns_dashboard_state(self, history_steps=1)
            except Exception as restore_err:
                logger.warning(f"[EINV] Cleanup after disabled button failed: {restore_err}")
            raise RuntimeError("E-Invoice button disabled for this period")
    except RuntimeError:
        raise
    except Exception as e:
        logger.exception(
            f"[EINV] Unexpected error checking download button state for period {self._current_period}: {e}"
        )
        raise

    target_dir = io_context.nested_download_dir("EINV", self._current_fy)
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        await self.set_browser_download_dir(str(target_dir))
    except Exception as exc:
        logger.debug(f"[EINV] Could not set browser download dir: {exc}")

    before_names = set()
    try:
        before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
    except Exception:
        before_names = set()

    downloaded: List[str] = []

    try:
        async with self.page.expect_download(timeout=60000) as download_info:
            try:
                await download_locator.click(timeout=8000)
            except Exception:
                await self.page.evaluate("el => el.click()", await download_locator.element_handle())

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

            filename = _build_einv_filename(self, suggested)
            filepath = target_dir / filename
            await io_context.save_playwright_download(download, filepath, download_url)

            if not io_context.validate_download_identity(
                filepath,
                return_type="EINV",
                format_type="excel",
                expected_period=self._current_period,
                suggested_filename=suggested,
                download_url=download_url,
            ):
                try:
                    filepath.unlink(missing_ok=True)
                except Exception:
                    pass
                raise RuntimeError("Downloaded file failed E-Invoice identity validation")

            downloaded.append(str(filepath))

            # TODO: Some periods may expose multiple E-Invoice files. Once the live
            # portal variants are captured, iterate all available file rows/buttons
            # and download each file one by one into the same EINV folder.

    except Exception as exc:
        logger.warning(f"[EINV] expect_download failed, attempting folder-detect fallback: {exc}")
        fallback_file = await io_context.wait_for_new_downloaded_file(
            target_dir=target_dir,
            before_names=before_names,
            suffixes=(".xlsx", ".xls"),
            timeout_sec=25.0,
        )
        if fallback_file and io_context.validate_download_identity(
            fallback_file,
            return_type="EINV",
            format_type="excel",
            expected_period=self._current_period,
        ):
            renamed = fallback_file.with_name(_build_einv_filename(self, fallback_file.name))
            if renamed != fallback_file:
                try:
                    fallback_file.replace(renamed)
                    fallback_file = renamed
                except Exception as rename_err:
                    logger.warning(f"[EINV] Fallback rename failed: {rename_err}")
            downloaded.append(str(fallback_file))
        else:
            try:
                await restore_returns_dashboard_state(self, history_steps=1)
            except Exception as restore_err:
                logger.warning(f"[EINV] Cleanup after failure failed: {restore_err}")
            await self._restore_default_download_dir()
            raise RuntimeError(f"E-Invoice download failed: {exc}")

    try:
        await restore_returns_dashboard_state(self, history_steps=1)
    finally:
        await self._restore_default_download_dir()

    return downloaded
