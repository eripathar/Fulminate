from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from pathlib import Path
from types import EllipsisType
from typing import TYPE_CHECKING, Awaitable, Callable, List

from Application.downloads.browser_period_rules import browser_period_to_mmyyyy
from Application.browser_core.auth_conditions import PortalAuthCondition, PortalAuthRequiredError
from Application.downloads.availability_catalog import DIRECT_API_UNAVAILABLE, requires_direct_api
from Application.downloads.ledger_downloads import is_ledger_download, run_ledger_downloads
from Application.downloads.item_tracking import API_COLUMN_BY_RETURN_TYPE, DownloadItemTracker
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from Application.modules.registry import get_module_registry
from loguru import logger

from Application.orchestrator import (
    DownloadJob,
    DownloadResult,
    _append_browser_download_once,
    _build_background_wait_message,
    _merge_heading_labels,
    _report,
    run_multi_tab,
    run_sequential,
)

if TYPE_CHECKING:
    from Application.main_browser_automation import GSTDownloader


async def _ensure_portal_still_authenticated(downloader: "GSTDownloader") -> None:
    if not downloader.is_browser_running():
        raise PortalAuthRequiredError(PortalAuthCondition.BROWSER_CLOSED, "GST portal closed. Reconnect to continue downloads.")
    if await asyncio.wait_for(downloader.check_login_status(), timeout=8):
        raise PortalAuthRequiredError(PortalAuthCondition.SESSION_LOST, "GST login is required to continue downloads.")


UNRESOLVED_API_INTEGRATION = ...


@dataclass(frozen=True)
class PendingDownload:
    result: DownloadResult
    finish: Callable[[bool], Awaitable[DownloadResult]]


async def _close_integration(execution) -> None:
    try:
        await execution.close()
    except Exception as exc:
        logger.warning("Could not close the download transport ({})", type(exc).__name__)


def _fail_api_items(job: DownloadJob, return_type: str, error: str) -> None:
    column = API_COLUMN_BY_RETURN_TYPE.get(return_type)
    if not column:
        return
    tracker = job.item_tracker
    previous = tracker.snapshot()
    for period in job.periods:
        normalized = browser_period_to_mmyyyy(period) or period
        item = previous.get(tracker.ensure(normalized, column), {})
        # API generation that was still pending is lost with the failed start, so it cannot finish later.
        if item.get("status") in {None, "queued", "running"} or (item.get("status"), item.get("source")) == ("pending", "api"):
            tracker.fail(normalized, column, source="api", error=error)


async def run_downloads(
    downloader: "GSTDownloader", job: DownloadJob,
    *, api_integration: Callable | None | EllipsisType = UNRESOLVED_API_INTEGRATION,
) -> DownloadResult:
    """Coordinate browser work and optional API work within one download job."""

    prev = getattr(downloader, "_manual_download_capture_enabled", True)
    downloader._manual_download_capture_enabled = False
    browser_files: List[str] = []
    api_files: List[str] = []
    completed_labels: List[str] = []
    execution = None
    foreground_owns_execution = True
    initial_errors: list[str] = []
    item_tracker = job.item_tracker or DownloadItemTracker(job.item_specs, update_callback=job.item_status_callback)
    job.item_tracker = item_tracker

    try:
        return_browser_downloads = [download for download in job.browser_downloads if not is_ledger_download(download)]
        ledger_browser_downloads = [download for download in job.browser_downloads if is_ledger_download(download)]
        api_return_types = [str(rt or "").strip().upper() for rt in job.api_return_types if str(rt or "").strip()]
        gstr1_browser_requested = ('GSTR1', 'zip') in return_browser_downloads
        return_browser_downloads = [item for item in return_browser_downloads if item != ('GSTR1', 'zip')]
        if gstr1_browser_requested:
            api_return_types = [item for item in api_return_types if item != 'GSTR1']
        if api_integration is UNRESOLVED_API_INTEGRATION:
            api_integration = get_module_registry().load_interaction("download-api") if api_return_types else None
        direct_api_available = api_integration is not None
        gstr1_browser_requested = gstr1_browser_requested or (not direct_api_available and 'GSTR1' in api_return_types)
        from Application.downloads.gstr1_browser_jobs import run_period as run_gstr1_browser_period
        if api_return_types and not direct_api_available and "GSTR2B" in api_return_types:
            _append_browser_download_once(return_browser_downloads, ("GSTR2B", "json"))

        if api_return_types and not direct_api_available:
            for return_type in api_return_types:
                if not requires_direct_api(return_type):
                    continue
                _fail_api_items(job, return_type, DIRECT_API_UNAVAILABLE)
                _report(job, DIRECT_API_UNAVAILABLE)
                initial_errors.append(DIRECT_API_UNAVAILABLE)

        if api_return_types and direct_api_available:
            execution = api_integration(
                downloader, job, api_return_types,
                lambda period: run_gstr1_browser_period(downloader, job, period),
            )
            try:
                initial = await execution.start()
            except Exception as exc:
                for return_type in api_return_types:
                    _fail_api_items(job, return_type, str(exc))
                raise
            api_files.extend(str(path) for path in initial.downloaded_files)
            completed_labels = _merge_heading_labels(completed_labels, *initial.completed_labels)
            initial_errors.extend(initial.errors)
            for message in initial.errors:
                _report(job, message)

        if return_browser_downloads:
            browser_job = DownloadJob(
                periods=list(job.periods),
                browser_downloads=return_browser_downloads,
                api_return_types=[],
                download_dir=job.download_dir,
                gstin_folder=job.gstin_folder,
                item_specs=list(job.item_specs),
                item_status_callback=job.item_status_callback,
                item_tracker=item_tracker,
                progress_callback=job.progress_callback,
                stop_flag=job.stop_flag,
                prompt_2b_playwright_fallback=job.prompt_2b_playwright_fallback,
                browser_item_timeout_sec=job.browser_item_timeout_sec,
                on_browser_files_saved=browser_files.extend,
            )
            tabs = downloader._get_browser_tabs_from_env(default=1)
            if tabs > 1 and len(job.periods) > 1:
                browser_files = await run_multi_tab(downloader, browser_job, tabs=tabs)
            else:
                browser_files = await run_sequential(downloader, browser_job, assume_logged_in=False)

        if gstr1_browser_requested:
            from Application.returns.gstr1_download_page import Gstr1GenerationPending, Gstr1ZipDownloadError

            for period in job.periods:
                try:
                    browser_files.extend(str(path) for path in await run_gstr1_browser_period(downloader, job, period))
                except Gstr1GenerationPending:
                    if job.gstr1_browser_generation == "wait":
                        raise
                except (Gstr1ZipDownloadError, TimeoutError, PlaywrightTimeoutError):
                    await _ensure_portal_still_authenticated(downloader)

        if ledger_browser_downloads:
            ledger_files: list[str] = []
            try:
                ledger_files = await run_ledger_downloads(
                    downloader,
                    periods=job.periods,
                    downloads=ledger_browser_downloads,
                    download_root=job.download_dir,
                    gstin_folder=str(job.gstin_folder or getattr(downloader, "gstin_folder", "") or ""),
                    progress_callback=job.progress_callback,
                    stop_flag=job.stop_flag,
                    on_files_saved=ledger_files.extend,
                    on_item_timeout=lambda: _ensure_portal_still_authenticated(downloader),
                    item_tracker=item_tracker,
                )
            finally:
                browser_files.extend(ledger_files)
            if ledger_files:
                ledger_labels = []
                if any(download[0].upper() == "ECL" for download in ledger_browser_downloads):
                    ledger_labels.append("ECL")
                if any(download[0].upper() == "ECRL" for download in ledger_browser_downloads):
                    ledger_labels.append("ECrL")
                if any(download[0].upper() == "ECRR" for download in ledger_browser_downloads):
                    ledger_labels.append("ECRR")
                completed_labels = _merge_heading_labels(completed_labels, *ledger_labels)

        if execution is not None and execution.waiting_labels:
            waiting = {
                key for key, item in item_tracker.snapshot().items()
                if item["status"] in {"pending", "running"} and item["source"] == "api"
            }
            stopped_message = "Download stopped by user"

            def fail_waiting(error: str) -> None:
                for key, item in item_tracker.snapshot().items():
                    if key in waiting and item["status"] in {"queued", "pending", "running"}:
                        item_tracker.fail(item["period"], item["column_key"], source=item["source"], error=error)

            async def poll():
                try:
                    return await execution.poll()
                except Exception as exc:
                    fail_waiting(str(exc))
                    raise

            def polling_stopped() -> bool:
                if not job.stop_flag or not job.stop_flag():
                    return False
                items = item_tracker.snapshot()
                return any(items[key]["status"] not in {"success", "skipped"} for key in waiting)

            if job.stop_flag and job.stop_flag():
                fail_waiting(stopped_message)
                raise RuntimeError(stopped_message)

            if job.defer_generation_polling and job.on_background_wait_started:
                waiting_labels = execution.waiting_labels
                message = _build_background_wait_message(completed_labels=completed_labels, waiting_labels=waiting_labels)
                _report(job, message)
                partial = DownloadResult(
                    success=True,
                    files=[Path(path) for path in browser_files + api_files],
                    skipped_periods=[],
                    errors=list(initial_errors),
                    message=message,
                    background_pending=True,
                    background_message=message,
                    completed_labels=list(completed_labels),
                    item_results=item_tracker.snapshot(),
                )

                async def finish(stopped: bool) -> DownloadResult:
                    files = list(partial.files)
                    errors = list(initial_errors)
                    labels = list(completed_labels)
                    try:
                        stopped = stopped or bool(job.stop_flag and job.stop_flag())
                        if not stopped:
                            polled = await poll()
                            files.extend(polled.downloaded_files)
                            errors.extend(polled.errors)
                            labels = _merge_heading_labels(labels, *polled.completed_labels)
                            stopped = polling_stopped()
                        if stopped:
                            fail_waiting(stopped_message)
                    except Exception as exc:
                        errors.append(str(exc))
                    finally:
                        await _close_integration(execution)
                    items = item_tracker.snapshot()
                    errors.extend(str(item.get("error") or "A selected download failed.")
                                  for item in items.values() if item.get("status") == "failed")
                    errors = list(dict.fromkeys(errors))
                    return replace(
                        partial, success=not (stopped or errors), files=files, errors=errors,
                        message=stopped_message if stopped else errors[0] if errors
                        else f"Download complete: {len(files)} file(s)",
                        background_pending=False, background_message="", completed_labels=labels, item_results=items,
                    )

                # The caller now owns the continuation and must call finish() exactly once.
                job.on_background_wait_started({
                    "message": message, "completed_labels": list(completed_labels),
                    "waiting_labels": waiting_labels, "continuation": PendingDownload(partial, finish),
                })
                foreground_owns_execution = False
                return partial

            polled = await poll()
            api_files.extend(str(path) for path in polled.downloaded_files)
            completed_labels = _merge_heading_labels(completed_labels, *polled.completed_labels)
            if polling_stopped():
                fail_waiting(stopped_message)
                raise RuntimeError(stopped_message)
            if polled.errors:
                return DownloadResult(
                    success=bool(browser_files or api_files),
                    files=[Path(path) for path in browser_files + api_files],
                    skipped_periods=[],
                    errors=list(polled.errors),
                    message=polled.errors[0],
                    completed_labels=list(completed_labels),
                    item_results=item_tracker.snapshot(),
                )

        all_files = [Path(f) for f in browser_files] + [Path(f) for f in api_files]
        item_results = item_tracker.snapshot()
        item_errors = [
            str(item.get("error") or item.get("message") or "A selected download failed.")
            for item in item_results.values() if item.get("status") == "failed"
        ]
        all_errors = list(dict.fromkeys(item_errors + initial_errors))
        message = f"Download complete: {len(all_files)} file(s)"
        if all_errors:
            message = f"Download completed with {len(all_errors)} issue(s)"
        elif any(item.get("status") == "pending" for item in item_results.values()):
            message = "Some returns are still pending at GST."
        _report(job, message)
        return DownloadResult(
            success=bool(all_files) or not all_errors,
            completed_with_item_errors=bool(item_errors) and set(all_errors).issubset(item_errors),
            files=all_files,
            skipped_periods=[],
            errors=all_errors,
            message=message,
            completed_labels=list(completed_labels),
            item_results=item_results,
        )

    except Exception as exc:
        partial_files = [Path(f) for f in browser_files] + [Path(f) for f in api_files]
        return DownloadResult(
            success=False,
            files=partial_files,
            skipped_periods=[],
            errors=[str(exc)],
            message=str(exc),
            item_results=item_tracker.snapshot(),
        )

    finally:
        if execution is not None and foreground_owns_execution:
            await _close_integration(execution)
        try:
            await downloader._restore_default_download_dir()
        except Exception as exc:
            logger.warning("Could not restore browser downloads settings ({})", type(exc).__name__)
        finally:
            downloader._manual_download_capture_enabled = prev
