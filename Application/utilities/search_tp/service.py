from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from playwright.sync_api import Error as PlaywrightError, sync_playwright

from Application.modules.registry import get_module_registry
from Application.browser_core.gst_engine import launch_sync_gst_browser
from .portal import PORTAL_INVALID_GSTIN_NOTE, SearchTpPortal, SearchTpRecord
from .recovery_models import RecoveryAudit
from .workbook import reserve_search_tp_output_path, write_search_tp_workbook

_BROWSER_CLOSE_POLL_MS = 250
_MAXIMIZED_BROWSER_ARGS = ["--start-maximized"]


@dataclass(frozen=True)
class SearchTpProgress:
    completed: int
    total: int
    gstin: str
    status: str
    message: str


def run_search_tp(
    *,
    gstins: list[str],
    download_root: Path,
    headless: bool = True,
    browser_choice: str = "pw",
    keep_browser_open: bool = False,
    result_callback: Callable[[Path, list[SearchTpRecord]], None] | None = None,
    check_filing_status: bool = True,
    filing_fy_limit: int | None = 0,
    save_screenshots: bool = False,
    max_attempts: int = 5,
    recovery_audits: list[RecoveryAudit] | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Callable[[SearchTpProgress], None] | None = None,
) -> tuple[Path, list[SearchTpRecord]]:
    if not gstins:
        raise ValueError("No valid GSTINs to search.")

    registry = get_module_registry()
    module = registry.load_interaction("captcha-interaction")
    events = registry.load_interaction("captcha-events")
    interaction = module.create_search_interaction() if module else None
    observer = events.create_search_observer() if events else None
    manual_captcha = interaction is None or not interaction.automatic
    records: list[SearchTpRecord] = []
    total = len(gstins)

    browser_headless = False if manual_captcha or keep_browser_open else headless

    with reserve_search_tp_output_path(download_root) as output_path, sync_playwright() as playwright:
        screenshot_dir = output_path.parent / output_path.stem if save_screenshots else None
        browser_handle = launch_sync_gst_browser(
            playwright,
            browser_choice=browser_choice,
            headless=browser_headless,
            args=_MAXIMIZED_BROWSER_ARGS if not browser_headless else [],
        )
        browser = getattr(browser_handle, "browser", browser_handle)
        context_kwargs: dict[str, object] = {}
        if not browser_headless:
            context_kwargs["no_viewport"] = True
        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        portal = SearchTpPortal(
            page,
            interaction,
            observer=observer,
            check_filing_status=check_filing_status,
            filing_fy_limit=filing_fy_limit,
        )
        try:
            if manual_captcha and progress_callback:
                progress_callback(
                    SearchTpProgress(0, total, "", "manual_captcha", "Using visible browser for manual CAPTCHA")
                )
            for index, gstin in enumerate(gstins, start=1):
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("Stopped by user")
                if progress_callback:
                    message = (
                        f"Waiting for manual captcha for taxpayer {index}/{total}"
                        if manual_captcha
                        else f"Searching taxpayer {index}/{total}"
                    )
                    progress_callback(
                        SearchTpProgress(index - 1, total, gstin, "running", message)
                    )
                stop_after_record = False
                try:
                    record = portal.search_gstin(
                        gstin,
                        max_attempts=max_attempts,
                        cancel_event=cancel_event,
                        screenshot_dir=screenshot_dir,
                        screenshot_index=index,
                    )
                except Exception as exc:
                    record = SearchTpRecord(gstin=gstin, note=str(exc)[:260])
                    error_text = str(exc).lower()
                    if manual_captcha and (
                        "browser closed" in error_text
                        or "has been closed" in error_text
                        or "target page" in error_text
                    ):
                        stop_after_record = True
                portal_invalid = record.note == PORTAL_INVALID_GSTIN_NOTE
                records.append(record)
                if progress_callback:
                    found = bool(record.legal_name or record.trade_name or record.status)
                    if portal_invalid:
                        message = f"Taxpayer {index}/{total} rejected by GST portal as invalid"
                        status = "portal_invalid"
                    else:
                        message = (
                            f"Taxpayer {index}/{total} found"
                            if found
                            else f"Taxpayer {index}/{total} search completed with no data"
                        )
                        status = "found"
                    progress_callback(SearchTpProgress(index, total, gstin, status, message))
                    if found and check_filing_status:
                        progress_callback(
                            SearchTpProgress(index, total, gstin, "filing", f"Filing details captured for {index}/{total}")
                        )
                if stop_after_record:
                    break
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Stopped by user")
            if progress_callback:
                progress_callback(SearchTpProgress(total, total, "", "compiling", "Workbook data compiled"))
            write_search_tp_workbook(records, output_path, recovery_audits=recovery_audits or [])
            if result_callback:
                result_callback(output_path, records)
            if keep_browser_open:
                # Keep Playwright on its owning thread; publish the report before waiting.
                while browser.is_connected() and context.pages:
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    try:
                        context.pages[0].wait_for_timeout(_BROWSER_CLOSE_POLL_MS)
                    except Exception:
                        break
        finally:
            try:
                context.close()
            except PlaywrightError:
                if not keep_browser_open:
                    raise
            finally:
                browser_handle.close()

    return output_path, records
