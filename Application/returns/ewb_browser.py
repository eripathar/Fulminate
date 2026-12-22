from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from loguru import logger

from Application.browser_core.portal_health import ensure_portal_healthy, safe_action
from Application.returns._dashboard_restore import restore_returns_dashboard_state
from Application.returns._io_context import ReturnIOContext


@dataclass(frozen=True)
class EwbSectionConfig:
    code: str
    display_name: str
    card_selectors: tuple[str, ...]


_GSTR1_VIEW_SELECTORS = (
    '//text()[contains(., "GSTR1")]/ancestor::div[contains(@class,"card") or contains(@class,"rtn")]//button[contains(text(), "VIEW") and not(contains(text(), "SUMMARY"))]',
    '//text()[contains(., "Details of outward supplies")]/ancestor::div[1]//button[contains(text(), "VIEW")]',
    '//button[contains(text(), "VIEW") and not(contains(text(), "SUMMARY"))]',
)

_IMPORT_EWB_SELECTORS = (
    'xpath=//button[@data-ng-bind="trans.LBL_IMP_EWB"]',
    'button:has-text("Import EWb Data")',
    '//button[contains(normalize-space(.), "Import EWb Data")]',
)

_EWB_DOWNLOAD_SELECTORS = (
    'xpath=//button[@data-ng-click="downloadExcel()"]',
    'button:has-text("DOWNLOAD")',
    '//button[contains(normalize-space(.), "DOWNLOAD")]',
)

_EWB_GENERATE_SELECTORS = (
    'button:has-text("GENERATE FILE TO DOWNLOAD")',
    '//button[contains(normalize-space(.), "GENERATE FILE TO DOWNLOAD")]',
)

_PAGE_BACK_SELECTORS = (
    'button:has-text("Back")',
    '//button[normalize-space()="Back"]',
    'a:has-text("Back")',
    '//a[normalize-space()="Back"]',
)

_EXPORT_GUIDELINE_TEXT = "Please confirm to below guidelines for refund of IGST paid on export of goods"
_EXPORT_POPUP_OK_SELECTORS = (
    'button:has-text("Ok")',
    'button:has-text("OK")',
    '//button[normalize-space()="Ok"]',
    '//button[normalize-space()="OK"]',
)

_EWB_NO_DATA_TEXT = "For current tax period no EWB invoices are available to import."
_EWB_INFO_DIALOG_OK_SELECTORS = (
    'button:has-text("OK")',
    'button:has-text("Ok")',
    '//button[normalize-space()="OK"]',
    '//button[normalize-space()="Ok"]',
)

_GSTR1_EWB_SECTIONS: tuple[EwbSectionConfig, ...] = (
    EwbSectionConfig(
        code="B2B",
        display_name="4A, 4B, 6B, 6C - B2B, SEZ, DE Invoices",
        card_selectors=(
            'xpath=//a[contains(@data-ng-click, "auth/gstr1/b2b/summary")]',
            'xpath=//div[contains(@class,"headcard")]//div[normalize-space()="4A, 4B, 6B, 6C - B2B, SEZ, DE Invoices"]/ancestor::a[1]',
        ),
    ),
    EwbSectionConfig(
        code="B2CL",
        display_name="5 - B2C (Large) Invoices",
        card_selectors=(
            'xpath=//div[contains(@class,"headcard")]//div[normalize-space()="5 - B2C (Large) Invoices"]/ancestor::div[contains(@class,"col-lg-3")][1]',
            'xpath=//div[contains(@class,"headcard")][contains(normalize-space(.), "5 - B2C (Large) Invoices")]/ancestor::div[contains(@class,"col-lg-3")][1]',
        ),
    ),
    EwbSectionConfig(
        code="EXP",
        display_name="6A - Exports Invoices",
        card_selectors=(
            'xpath=//div[contains(@class,"headcard")]//div[normalize-space()="6A - Exports Invoices"]/ancestor::div[contains(@class,"col-lg-3")][1]',
            'xpath=//div[contains(@class,"headcard")][contains(normalize-space(.), "6A - Exports Invoices")]/ancestor::div[contains(@class,"col-lg-3")][1]',
        ),
    ),
    EwbSectionConfig(
        code="B2CS",
        display_name="7 - B2C (Others)",
        card_selectors=(
            'xpath=//div[contains(@class,"headcard")]//div[normalize-space()="7 - B2C (Others)"]/ancestor::div[contains(@class,"col-lg-3")][1]',
            'xpath=//div[contains(@class,"headcard")][contains(normalize-space(.), "7 - B2C (Others)")]/ancestor::div[contains(@class,"col-lg-3")][1]',
        ),
    ),
)


def _full_suffix(name: str | None) -> str:
    raw = str(name or "").strip()
    if not raw:
        return ".csv"
    path = Path(raw)
    suffixes = "".join(path.suffixes)
    return suffixes or ".csv"


def _build_ewb_filename(session, section_code: str, suggested_filename: str | None = None) -> str:
    gstin = str(getattr(session, "gstin", "") or "").strip().upper() or "UNKNOWNGSTIN"
    period = str(getattr(session, "_current_period", "") or "").strip() or "UNKNOWNPERIOD"
    download_date = datetime.now().strftime("%d%m%Y")
    suffix = _full_suffix(suggested_filename)
    return f"ewb_{section_code.lower()}_{gstin}_{period}_{download_date}{suffix}"


async def download_ewb_gstr1_tables(session, io_context: ReturnIOContext) -> List[str]:
    """Download all visible GSTR-1 E-Way Bill-backed tables.

    Scope for now:
    - GSTR-1 only
    - Iterates visible EWB-backed cards one by one
    - Skips sections that are unavailable or fail to expose a download path
    """
    self = session
    if not self.page:
        raise RuntimeError("Browser not started. Call start() first.")

    async def _settle_page(timeout_ms: int = 8000) -> None:
        try:
            await self.page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception:
            try:
                await self.page.wait_for_load_state("domcontentloaded", timeout=max(2000, timeout_ms // 2))
            except Exception:
                pass
        await asyncio.sleep(0.25)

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

    async def _page_contains_text(text: str) -> bool:
        try:
            body = await self.page.text_content("body")
        except Exception:
            return False
        return str(text or "").strip().lower() in str(body or "").lower()

    async def _page_has_any_selector(selectors) -> bool:
        for selector in selectors:
            try:
                locator = self.page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible():
                    return True
            except Exception:
                continue
        return False

    async def _gstr1_summary_ready() -> bool:
        current_url = str(getattr(self.page, "url", "") or "").rstrip("/").lower()
        if not current_url.endswith("/returns/auth/gstr1"):
            return False
        section_selectors = tuple(
            selector
            for section in _GSTR1_EWB_SECTIONS
            for selector in section.card_selectors
        )
        return await _page_has_any_selector(section_selectors)

    async def _restore_dashboard_for_retry() -> None:
        await self.navigate_to_returns(force_full=True)
        await self.set_period_and_search(self._current_fy, self._current_quarter, self._current_period_label)

    async def _open_gstr1_summary_from_dashboard() -> None:
        await _restore_dashboard_for_retry()
        view_clicked = await _click_first_matching(_GSTR1_VIEW_SELECTORS, description="[EWB] GSTR-1 VIEW retry")
        if not view_clicked:
            raise RuntimeError("Could not reopen GSTR-1 summary page during retry")
        if not await _wait_for_any_selector(
            tuple(selector for section in _GSTR1_EWB_SECTIONS for selector in section.card_selectors),
            description="[EWB] GSTR-1 summary cards",
            timeout_sec=8.0,
        ):
            raise RuntimeError("GSTR-1 summary page loaded without EWB-backed cards")

    async def _ensure_gstr1_summary() -> None:
        if await _gstr1_summary_ready():
            return
        await _open_gstr1_summary_from_dashboard()

    async def _click_page_back(*, description: str) -> bool:
        return await _click_first_matching(_PAGE_BACK_SELECTORS, description=description)

    async def _dismiss_export_guidelines_if_present(section: EwbSectionConfig) -> bool:
        if section.code != "EXP":
            return False
        if not await _page_contains_text(_EXPORT_GUIDELINE_TEXT):
            return False
        dismissed = await _click_first_matching(_EXPORT_POPUP_OK_SELECTORS, description="[EWB EXP] export popup OK")
        if dismissed:
            await _settle_page()
        return dismissed

    async def _dismiss_no_data_dialog_if_present(section: EwbSectionConfig) -> bool:
        if not await _page_contains_text(_EWB_NO_DATA_TEXT):
            return False
        dismissed = await _click_first_matching(
            _EWB_INFO_DIALOG_OK_SELECTORS,
            description=f"[EWB {section.code}] no-data OK",
        )
        if dismissed:
            await _settle_page()
        return dismissed

    async def _restore_gstr1_summary_state() -> None:
        if await _gstr1_summary_ready():
            return
        try:
            back_clicked = await _click_page_back(description="[EWB] page Back restore")
            if back_clicked:
                await _settle_page()
                await ensure_portal_healthy(
                    self,
                    label="ewb gstr1 summary back-button restore",
                    retries=1,
                    before_retry=_open_gstr1_summary_from_dashboard,
                    settle_timeout_ms=6000,
                )
                if await _gstr1_summary_ready():
                    return
        except Exception as exc:
            logger.warning(f"[EWB] Summary restore via page Back failed: {exc}")
        try:
            await self.page.evaluate("window.history.go(-1)")
            await _settle_page()
            await ensure_portal_healthy(
                self,
                label="ewb gstr1 summary restore",
                retries=1,
                before_retry=_open_gstr1_summary_from_dashboard,
                settle_timeout_ms=6000,
            )
            if await _gstr1_summary_ready():
                return
        except Exception as exc:
            logger.warning(f"[EWB] Summary restore via history failed: {exc}")
        await _open_gstr1_summary_from_dashboard()

    async def _restore_section_for_retry(section: EwbSectionConfig) -> None:
        await _restore_gstr1_summary_state()
        if not await _click_first_matching(section.card_selectors, description=f"[EWB {section.code}] card retry"):
            raise RuntimeError(f"Could not reopen {section.code} section during retry")

    target_dir = io_context.nested_download_dir("EWB", self._current_fy)
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        await self.set_browser_download_dir(str(target_dir))
    except Exception as exc:
        logger.debug(f"[EWB] Could not set browser download dir: {exc}")

    started_on_gstr1_summary = await _gstr1_summary_ready()
    downloaded_files: List[str] = []

    try:
        await _ensure_gstr1_summary()

        for section in _GSTR1_EWB_SECTIONS:
            logger.info(f"[EWB {section.code}] Starting section scan")

            await _restore_gstr1_summary_state()

            card_visible = await _wait_for_any_selector(
                section.card_selectors,
                description=f"[EWB {section.code}] card",
                timeout_sec=4.0,
            )
            if not card_visible:
                logger.warning(f"[EWB {section.code}] Card not visible on GSTR-1 page; skipping")
                continue

            section_opened = await safe_action(
                self,
                lambda sec=section: _click_first_matching(sec.card_selectors, description=f"[EWB {sec.code}] card"),
                label=f"ewb {section.code.lower()} section open",
                retries=2,
                settle_timeout_ms=8000,
                before_retry=lambda sec=section: _restore_section_for_retry(sec),
            )
            if not section_opened:
                logger.warning(f"[EWB {section.code}] Could not open section; skipping")
                continue

            await _dismiss_export_guidelines_if_present(section)

            import_visible = await _wait_for_any_selector(
                _IMPORT_EWB_SELECTORS,
                description=f"[EWB {section.code}] Import EWb Data",
                timeout_sec=4.0,
            )
            if not import_visible:
                logger.warning(f"[EWB {section.code}] Import EWb Data not available; skipping")
                continue

            import_clicked = await safe_action(
                self,
                lambda: _click_first_matching(_IMPORT_EWB_SELECTORS, description=f"[EWB {section.code}] Import EWb Data"),
                label=f"ewb {section.code.lower()} import click",
                retries=2,
                settle_timeout_ms=8000,
                before_retry=lambda sec=section: _restore_section_for_retry(sec),
            )
            if not import_clicked:
                logger.warning(f"[EWB {section.code}] Could not open EWB import page; skipping")
                continue

            if await _dismiss_no_data_dialog_if_present(section):
                logger.info(f"[EWB {section.code}] No EWB data for selected period; skipped after OK")
                continue

            download_visible = await _wait_for_any_selector(
                _EWB_DOWNLOAD_SELECTORS,
                description=f"[EWB {section.code}] DOWNLOAD",
                timeout_sec=6.0,
            )
            if not download_visible:
                if await _wait_for_any_selector(
                    _EWB_GENERATE_SELECTORS,
                    description=f"[EWB {section.code}] GENERATE FILE TO DOWNLOAD",
                    timeout_sec=2.0,
                ):
                    logger.warning(
                        f"[EWB {section.code}] Generation request page detected; "
                        "more-than-500 flow requires deferred handling."
                    )
                elif await _dismiss_no_data_dialog_if_present(section):
                    logger.info(f"[EWB {section.code}] No EWB data for selected period; skipped after OK")
                elif await _dismiss_export_guidelines_if_present(section):
                    logger.warning(f"[EWB {section.code}] Export popup resurfaced; section skipped")
                else:
                    logger.warning(f"[EWB {section.code}] EWB download button not available; skipping")
                continue

            download_locator = None
            for selector in _EWB_DOWNLOAD_SELECTORS:
                try:
                    locator = self.page.locator(selector).first
                    if await locator.count() > 0 and await locator.is_visible():
                        await locator.scroll_into_view_if_needed()
                        download_locator = locator
                        logger.info(f"[EWB {section.code}] Found download button with: {selector}")
                        break
                except Exception as exc:
                    logger.debug(f"[EWB {section.code}] Download selector failed ({selector}): {exc}")

            if not download_locator:
                logger.warning(f"[EWB {section.code}] EWB download button lookup failed; skipping")
                continue

            before_names = set()
            try:
                before_names = {p.name for p in target_dir.iterdir() if p.is_file()}
            except Exception:
                before_names = set()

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

                    filename = _build_ewb_filename(self, section.code, suggested)
                    filepath = target_dir / filename
                    await io_context.save_playwright_download(download, filepath, download_url)

                    if not io_context.validate_download_identity(
                        filepath,
                        return_type="EWB",
                        format_type=(Path(filename).suffix.lstrip(".").lower() or "csv"),
                        expected_period=self._current_period,
                        suggested_filename=suggested,
                        download_url=download_url,
                    ):
                        try:
                            filepath.unlink(missing_ok=True)
                        except Exception:
                            pass
                        logger.warning(f"[EWB {section.code}] Downloaded file failed identity validation; skipping")
                    else:
                        downloaded_files.append(str(filepath))
                        logger.info(f"[EWB {section.code}] Saved: {filepath}")

            except Exception as exc:
                logger.warning(f"[EWB {section.code}] Immediate download not captured: {exc}")
                fallback_file = await io_context.wait_for_new_downloaded_file(
                    target_dir=target_dir,
                    before_names=before_names,
                    suffixes=(".csv", ".zip", ".xlsx", ".xls", ".gz", ".tar"),
                    timeout_sec=25.0,
                )
                if fallback_file and io_context.validate_download_identity(
                    fallback_file,
                    return_type="EWB",
                    format_type=(fallback_file.suffix.lstrip(".").lower() or "csv"),
                    expected_period=self._current_period,
                ):
                    renamed = fallback_file.with_name(_build_ewb_filename(self, section.code, fallback_file.name))
                    if renamed != fallback_file:
                        try:
                            fallback_file.replace(renamed)
                            fallback_file = renamed
                        except Exception as rename_err:
                            logger.warning(f"[EWB {section.code}] Fallback rename failed: {rename_err}")
                    downloaded_files.append(str(fallback_file))
                    logger.info(f"[EWB {section.code}] Fallback saved: {fallback_file}")
                else:
                    if fallback_file:
                        try:
                            fallback_file.unlink(missing_ok=True)
                        except Exception:
                            pass
                    logger.warning(
                        f"[EWB {section.code}] No downloadable file detected within timeout; skipping. "
                        "Large-volume sections may require later manual pickup."
                    )

    finally:
        try:
            await _restore_gstr1_summary_state()
            if not started_on_gstr1_summary:
                await restore_returns_dashboard_state(self, history_steps=1)
        except Exception as restore_err:
            logger.warning(f"[EWB] Final dashboard restore failed: {restore_err}")
        await self._restore_default_download_dir()

    return downloaded_files