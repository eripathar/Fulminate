from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, List, Literal, Optional, Tuple

from Application.browser_core.auth_conditions import PortalAuthRequiredError
from Application.browser_core.login import ensure_portal_login
from Application.browser_core.portal_health import GSTPortalRecoveryError, ensure_portal_healthy
from Application.downloads.browser_period_rules import (
    browser_period_to_mmyyyy,
    mmyyyy_to_browser_period,
    normalize_browser_period_token,
)
from Application.downloads.item_tracking import (
    DOWNLOAD_COLUMN_BY_BROWSER_TARGET,
    DownloadItemSpec,
    DownloadItemTracker,
)
from Application.downloads.download_fallbacks import (
    flatten_download_output as _flatten_download_output,
    friendly_return_label as _friendly_return_label,
    run_playwright_gstr2b_json_for_period,
)
from Application.downloads.ledger_downloads import is_ledger_download, run_ledger_downloads
from Application.processing.download_io import DownloadStorageFullError
from loguru import logger

if TYPE_CHECKING:
    from Application.main_browser_automation import GSTDownloader


@dataclass
class DownloadJob:
    periods: List[str]
    browser_downloads: List[Tuple[str, str]]
    api_return_types: List[str]
    download_dir: Path
    gstin_folder: Optional[str] = None
    progress_callback: Optional[Callable[[str], None]] = None
    stop_flag: Optional[Callable[[], bool]] = None
    prompt_2b_playwright_fallback: Optional[Callable[[str], bool]] = None
    defer_generation_polling: bool = False
    on_background_wait_started: Optional[Callable[[Dict[str, Any]], None]] = None
    item_specs: List[DownloadItemSpec] = field(default_factory=list)
    item_status_callback: Optional[Callable[[Dict[str, Dict[str, object]]], None]] = None
    api_item_timeout_sec: int = 15
    browser_item_timeout_sec: int = 120
    gstr2b_api_failure_threshold: int = 3
    item_tracker: Optional[Any] = None
    confirm_unfiled_gstr3b: Callable[..., Awaitable[bool]] | None = None
    on_browser_files_saved: Callable[[list[str]], None] | None = None
    gstr1_browser_generation: Literal["wait", "defer", "recheck"] = "wait"
    expected_portal_registration: str | None = None
    expected_portal_session: object | None = None
    verified_portal_context: object | None = None


@dataclass
class DownloadResult:
    success: bool
    files: List[Path]
    skipped_periods: List[Dict[str, str]]
    errors: List[str]
    message: str = ""
    background_pending: bool = False
    background_message: str = ""
    completed_labels: List[str] = field(default_factory=list)
    item_results: Dict[str, Dict[str, object]] = field(default_factory=dict)
    completed_with_item_errors: bool = False


def _report(job: DownloadJob, message: str) -> None:
    if job.progress_callback:
        try:
            job.progress_callback(message)
        except Exception:
            pass


def _merge_heading_labels(base: list[str], *labels: object) -> list[str]:
    out = list(base)
    for label in labels:
        text = str(label or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _build_background_wait_message(*, completed_labels: list[str], waiting_labels: list[str]) -> str:
    completed = ", ".join([label for label in completed_labels if label])
    waiting = ", ".join([label for label in waiting_labels if label])
    if completed and waiting:
        return f"Download partially complete: {completed}. Waiting for generation: {waiting}."
    if waiting:
        return f"Waiting for generation: {waiting}."
    return "Waiting for generation."


def _append_browser_download_once(downloads: list[Tuple[str, str]], target: Tuple[str, str]) -> None:
    normalized = (str(target[0]), str(target[1]))
    if normalized not in downloads:
        downloads.append(normalized)


async def run_sequential(
    downloader: "GSTDownloader",
    job: DownloadJob,
    assume_logged_in: bool = False,
) -> List[str]:
    """Single-tab download loop preserving legacy GSTDownloader behavior."""
    from Application.main_browser_automation import _trace_md
    from Application.returns import build_return_io_context

    downloaded_files: List[str] = []
    io_context = build_return_io_context(downloader)

    def record_saved(paths: list[str]) -> None:
        downloaded_files.extend(paths)
        if job.on_browser_files_saved is not None:
            job.on_browser_files_saved(paths)

    try:
        await downloader.ensure_browser_started()

        if not downloader.page or "gst.gov.in" not in downloader.page.url:
            await downloader.navigate_to_gst_portal()

        if assume_logged_in:
            logger.info("Assuming logged in (multi-tab worker).")
        else:
            performed_login = await ensure_portal_login(downloader)
            if performed_login:
                logger.info("Login completed. Now proceeding to download returns...")
            else:
                logger.info("Already logged in! Proceeding with downloads...")

        if not downloader.gstin:
            try:
                gstin, bname = await downloader.extract_gstin()
                logger.info(f"Extracted GSTIN: {gstin}, Business: {bname}")
            except Exception as e:
                logger.warning(f"Could not extract GSTIN: {e}")

        if not assume_logged_in:
            await downloader._maybe_store_client_profile_after_login()

        effective_periods = list(job.periods)
        if not assume_logged_in:
            valid_periods, skipped = downloader._filter_periods_by_registration(effective_periods)
            if skipped:
                skipped_labels = ", ".join([entry.get("period", "") for entry in skipped if entry.get("period")])
                msg = f"Skipping pre-registration periods: {skipped_labels}"
                logger.warning(msg)
                _trace_md(f"[PROFILE PERIOD FILTER] {msg}")
            effective_periods = valid_periods
            if not effective_periods:
                raise RuntimeError("All selected periods are before the Date of Registration; nothing to download.")

        normalized_periods: List[str] = []
        for period in effective_periods:
            normalized = normalize_browser_period_token(period)
            if not normalized:
                raise RuntimeError(
                    f"Invalid browser period format: {period}. Expected MMYYYY or FY_Quarter_Month."
                )
            normalized_periods.append(normalized)
        effective_periods = normalized_periods
        tds_tcs_only = bool(job.browser_downloads) and all(
            str(return_type).upper() == "GSTR2X" and str(format_type).lower() == "pdf"
            for return_type, format_type in job.browser_downloads
        )

        logger.info("Starting automatic browser return navigation...")
        if not tds_tcs_only:
            try:
                await downloader.navigate_to_returns()
                logger.info("Successfully navigated to Returns Dashboard!")
            except Exception as e:
                logger.error(f"Failed to navigate to Returns Dashboard: {e}")
                raise Exception(f"Navigation failed: {e}")
        if tds_tcs_only:
            logger.info("Starting automatic navigation to TDS and TCS credit received page...")
            await downloader.navigate_to_tds_tcs_credit_received(force_full=True)

        for period in effective_periods:
            if job.stop_flag and job.stop_flag():
                raise RuntimeError("Download stopped by user")

            try:
                logger.info(f"📋 Processing period: {period}")
                fy, quarter, month = period.split('_', 2)
                if tds_tcs_only:
                    _report(job, f"{month} {fy} | Preparing TDS and TCS credit received")
                else:
                    _report(job, f"{month} {fy} | Preparing returns dashboard")

                setattr(downloader, "_current_fy", fy)
                setattr(downloader, "_current_quarter", quarter)
                setattr(downloader, "_current_period_label", month)
                setattr(downloader, "_current_period", downloader._period_from_fy_month(fy, month))
                if tds_tcs_only:
                    current_url = str(getattr(downloader.page, "url", "") or "").lower()
                    if "comptds" not in current_url or "offlinedownload" in current_url:
                        logger.info(f"TDS/TCS page missing before period {period}; forcing full navigation")
                        await downloader.navigate_to_tds_tcs_credit_received(force_full=True)
                else:
                    current_url = str(getattr(downloader.page, "url", "") or "").lower()
                    dashboard_missing = "return.gst.gov.in" not in current_url or "dashboard" not in current_url
                    if dashboard_missing:
                        logger.info(f"Returns dashboard missing before period {period}; forcing full navigation")
                        await downloader.navigate_to_returns(force_full=True)

                    try:
                        await downloader.set_period_and_search(fy, quarter, month)
                    except Exception as period_error:
                        if "Could not set Quarter to" in str(period_error):
                            logger.warning(
                                f"Quarter selection failed for {period}. Forcing full dashboard navigation and retrying once..."
                            )
                            await downloader.navigate_to_returns(force_full=True)
                            await downloader.set_period_and_search(fy, quarter, month)
                        else:
                            raise

                needs_re_search = False

                for return_type, format_type in job.browser_downloads:
                    if job.stop_flag and job.stop_flag():
                        raise RuntimeError("Download stopped by user")
                    item_period = browser_period_to_mmyyyy(period) or period
                    item_column_key = DOWNLOAD_COLUMN_BY_BROWSER_TARGET.get((str(return_type), str(format_type)))
                    item_source = "browser"
                    _trace_md(
                        f"[DOWNLOAD DISPATCH][TRACE] start period={period} return={return_type} format={format_type}"
                    )
                    if job.item_tracker and item_column_key:
                        job.item_tracker.start(
                            item_period,
                            item_column_key,
                            source=item_source,
                            message=f"{month} {fy} | {_friendly_return_label(return_type, format_type)} | Running",
                        )
                    await ensure_portal_healthy(
                        downloader,
                        label=f"pre-dispatch {return_type} {format_type}",
                        retries=2,
                        settle_timeout_ms=8000,
                        before_retry=(
                            (lambda: downloader.navigate_to_tds_tcs_credit_received(force_full=True))
                            if tds_tcs_only
                            else lambda fy=fy, quarter=quarter, month=month: _recover_current_returns_context(
                                downloader, fy, quarter, month
                            )
                        ),
                    )
                    if needs_re_search:
                        if tds_tcs_only:
                            logger.info(f"Re-navigating to TDS/TCS page for {return_type} {format_type}...")
                            _trace_md(
                                f"[DOWNLOAD DISPATCH][TRACE] re_search period={period} return={return_type} format={format_type}"
                            )
                            _report(job, f"{month} {fy} | Restoring TDS and TCS page")
                            await downloader.navigate_to_tds_tcs_credit_received(force_full=True)
                            needs_re_search = False
                            continue
                        logger.info(f"Re-navigating to dashboard for {return_type} {format_type}...")
                        _trace_md(
                            f"[DOWNLOAD DISPATCH][TRACE] re_search period={period} return={return_type} format={format_type}"
                        )
                        _report(job, f"{month} {fy} | Restoring dashboard for {_friendly_return_label(return_type, format_type)}")
                        await downloader.navigate_to_returns(force_full=True)
                        await downloader.set_period_and_search(fy, quarter, month)
                        needs_re_search = False

                    try:
                        _report(job, f"{month} {fy} | {_friendly_return_label(return_type, format_type)} | Downloading")
                        if return_type.upper() == "GSTR2B":
                            try:
                                output = await asyncio.wait_for(
                                    downloader.download_gstr2b(format_type, io_context=io_context),
                                    timeout=float(job.browser_item_timeout_sec),
                                )
                                verified_paths = [
                                    path for path in _flatten_download_output(output)
                                    if path and downloader._verify_downloaded_file(path)
                                ]
                                if verified_paths:
                                    record_saved(verified_paths)
                                    logger.info(f"Downloaded GSTR2B {format_type} for {period}: {verified_paths}")
                                    _trace_md(
                                        f"[DOWNLOAD DISPATCH][TRACE] success period={period} return=GSTR2B format={format_type} file={verified_paths}"
                                    )
                                    count_suffix = f" ({len(verified_paths)})" if len(verified_paths) > 1 else ""
                                    _report(job, f"{month} {fy} | {_friendly_return_label(return_type, format_type)} | Downloaded{count_suffix}")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.succeed(item_period, item_column_key, source=item_source)
                                else:
                                    logger.warning(f"GSTR2B {format_type} for {period}: download not verified")
                                    _trace_md(
                                        f"[DOWNLOAD DISPATCH][TRACE] unverified period={period} return=GSTR2B format={format_type}"
                                    )
                                    _report(job, f"{month} {fy} | {_friendly_return_label(return_type, format_type)} | Not verified")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.fail(
                                            item_period,
                                            item_column_key,
                                            source=item_source,
                                            error="Playwright download was not verified",
                                        )
                            except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                                raise
                            except Exception as e:
                                logger.error(f"Failed to download GSTR2B {format_type} for {period}: {e}")
                                _trace_md(
                                    f"[DOWNLOAD DISPATCH][TRACE] error period={period} return=GSTR2B format={format_type} err={e}"
                                )
                                _report(job, f"{month} {fy} | {_friendly_return_label(return_type, format_type)} | Failed")
                                if job.item_tracker and item_column_key:
                                    job.item_tracker.fail(item_period, item_column_key, source=item_source, error=str(e))
                                needs_re_search = True
                                continue

                        elif return_type.upper() == "GSTR1" and format_type.lower() == "pdf":
                            try:
                                filepath = await asyncio.wait_for(
                                    downloader.download_gstr1_pdf(io_context=io_context),
                                    timeout=float(job.browser_item_timeout_sec),
                                )
                                if filepath and downloader._verify_downloaded_file(filepath):
                                    record_saved([filepath])
                                    logger.info(f"[GSTR-1 PDF] Downloaded for {period}: {filepath}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] success period={period} return=GSTR1 format=pdf file={filepath}")
                                    _report(job, f"{month} {fy} | GSTR-1 PDF | Downloaded")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.succeed(item_period, item_column_key, source=item_source)
                                else:
                                    logger.warning(f"[GSTR-1 PDF] Download not verified for {period}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] unverified period={period} return=GSTR1 format=pdf")
                                    _report(job, f"{month} {fy} | GSTR-1 PDF | Not verified")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.fail(item_period, item_column_key, source=item_source, error="Playwright download was not verified")
                            except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                                raise
                            except Exception as e:
                                logger.warning(f"[GSTR-1 PDF] Skipped {period}: {e}")
                                _trace_md(f"[DOWNLOAD DISPATCH][TRACE] skipped period={period} return=GSTR1 format=pdf err={e}")
                                _report(job, f"{month} {fy} | GSTR-1 PDF | {e}")
                                if job.item_tracker and item_column_key:
                                    job.item_tracker.fail(item_period, item_column_key, source=item_source, error=str(e))

                        elif return_type.upper() == "GSTR3B" and format_type.lower() == "pdf":
                            try:
                                filepath = await asyncio.wait_for(
                                    downloader.download_gstr3b_pdf(io_context=io_context),
                                    timeout=float(job.browser_item_timeout_sec),
                                )
                                if filepath and downloader._verify_downloaded_file(filepath):
                                    record_saved([filepath])
                                    logger.info(f"[GSTR-3B PDF] Downloaded for {period}: {filepath}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] success period={period} return=GSTR3B format=pdf file={filepath}")
                                    _report(job, f"{month} {fy} | GSTR-3B PDF | Downloaded")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.succeed(item_period, item_column_key, source=item_source)
                                else:
                                    logger.warning(f"[GSTR-3B PDF] Download not verified for {period}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] unverified period={period} return=GSTR3B format=pdf")
                                    _report(job, f"{month} {fy} | GSTR-3B PDF | Not verified")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.fail(item_period, item_column_key, source=item_source, error="Playwright download was not verified")
                            except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                                raise
                            except Exception as e:
                                logger.warning(f"[GSTR-3B PDF] Skipped {period}: {e}")
                                _trace_md(f"[DOWNLOAD DISPATCH][TRACE] skipped period={period} return=GSTR3B format=pdf err={e}")
                                _report(job, f"{month} {fy} | GSTR-3B PDF | {e}")
                                if job.item_tracker and item_column_key:
                                    job.item_tracker.fail(item_period, item_column_key, source=item_source, error=str(e))

                        elif return_type.upper() == "GSTR3B" and format_type.lower() == "sysgen_pdf":
                            try:
                                filepath = await asyncio.wait_for(
                                    downloader.download_gstr3b_sysgen_pdf(io_context=io_context),
                                    timeout=float(job.browser_item_timeout_sec),
                                )
                                if filepath and downloader._verify_downloaded_file(filepath):
                                    record_saved([filepath])
                                    logger.info(f"[GSTR-3B SYSGEN PDF] Downloaded for {period}: {filepath}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] success period={period} return=GSTR3B format=sysgen_pdf file={filepath}")
                                    _report(job, f"{month} {fy} | GSTR-3B Sysgen PDF | Downloaded")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.succeed(item_period, item_column_key, source=item_source)
                                else:
                                    logger.warning(f"[GSTR-3B SYSGEN PDF] Download not verified for {period}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] unverified period={period} return=GSTR3B format=sysgen_pdf")
                                    _report(job, f"{month} {fy} | GSTR-3B Sysgen PDF | Not verified")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.fail(item_period, item_column_key, source=item_source, error="Playwright download was not verified")
                            except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                                raise
                            except Exception as e:
                                reason = str(e) or (
                                    "GSTR-3B SysGen PDF download timed out." if isinstance(e, TimeoutError)
                                    else f"GSTR-3B SysGen PDF download failed ({type(e).__name__})."
                                )
                                logger.warning(f"[GSTR-3B SYSGEN PDF] Failed {period}: {reason}")
                                _trace_md(f"[DOWNLOAD DISPATCH][TRACE] failed period={period} return=GSTR3B format=sysgen_pdf err={reason}")
                                _report(job, f"{month} {fy} | GSTR-3B Sysgen PDF | {reason}")
                                if job.item_tracker and item_column_key:
                                    job.item_tracker.fail(item_period, item_column_key, source=item_source, error=reason)

                        elif return_type.upper() == "GSTR2X" and format_type.lower() == "pdf":
                            try:
                                filepath = await asyncio.wait_for(
                                    downloader.download_tds_tcs_credit_received_pdf(io_context=io_context),
                                    timeout=float(job.browser_item_timeout_sec),
                                )
                                if filepath and downloader._verify_downloaded_file(filepath):
                                    record_saved([filepath])
                                    logger.info(f"[TDS/TCS PDF] Downloaded for {period}: {filepath}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] success period={period} return=GSTR2X format=pdf file={filepath}")
                                    _report(job, f"{month} {fy} | TDS and TCS PDF | Downloaded")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.succeed(item_period, item_column_key, source=item_source)
                                elif filepath is None:
                                    logger.info(f"[TDS/TCS PDF] Not filed for {period}; skipping download")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] skipped period={period} return=GSTR2X format=pdf reason=not_filed")
                                    _report(job, f"{month} {fy} | TDS and TCS PDF | Not filed")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.skip(
                                            item_period,
                                            item_column_key,
                                            source=item_source,
                                            message="Not filed for selected period",
                                        )
                                else:
                                    logger.warning(f"[TDS/TCS PDF] Download not verified for {period}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] unverified period={period} return=GSTR2X format=pdf")
                                    _report(job, f"{month} {fy} | TDS and TCS PDF | Not verified")
                                    if job.item_tracker and item_column_key:
                                        job.item_tracker.fail(
                                            item_period,
                                            item_column_key,
                                            source=item_source,
                                            error="Playwright download was not verified",
                                        )
                            except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                                raise
                            except Exception as e:
                                logger.warning(f"[TDS/TCS PDF] Skipped {period}: {e}")
                                _trace_md(f"[DOWNLOAD DISPATCH][TRACE] skipped period={period} return=GSTR2X format=pdf err={e}")
                                _report(job, f"{month} {fy} | TDS and TCS PDF | {str(e) or 'Download timed out.' if isinstance(e, TimeoutError) else str(e) or 'Download failed.'}")
                                if job.item_tracker and item_column_key:
                                    job.item_tracker.fail(item_period, item_column_key, source=item_source, error=str(e) or ("Download timed out." if isinstance(e, TimeoutError) else "Download failed."))

                        elif return_type.upper() == "EINV" and format_type.lower() == "excel":
                            try:
                                filepaths = await downloader.download_einv_excel(io_context=io_context)
                                verified_files = [fp for fp in filepaths if fp and downloader._verify_downloaded_file(fp)]
                                if verified_files:
                                    record_saved(verified_files)
                                    logger.info(f"[EINV] Downloaded {len(verified_files)} file(s) for {period}")
                                    _trace_md(
                                        f"[DOWNLOAD DISPATCH][TRACE] success period={period} return=EINV format=excel files={verified_files}"
                                    )
                                    _report(job, f"{month} {fy} | Einvoice | Downloaded ({len(verified_files)})")
                                else:
                                    logger.warning(f"[EINV] Download not verified for {period}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] unverified period={period} return=EINV format=excel")
                                    _report(job, f"{month} {fy} | Einvoice | Not verified")
                            except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                                raise
                            except Exception as e:
                                logger.warning(f"[EINV] Skipped {period}: {e}")
                                _trace_md(f"[DOWNLOAD DISPATCH][TRACE] skipped period={period} return=EINV format=excel err={e}")
                                _report(job, f"{month} {fy} | Einvoice | {e}")

                        elif return_type.upper() == "EWB":
                            try:
                                filepaths = await downloader.download_ewb_gstr1_tables(io_context=io_context)
                                verified_files = [fp for fp in filepaths if fp and downloader._verify_downloaded_file(fp)]
                                if verified_files:
                                    record_saved(verified_files)
                                    logger.info(f"[EWB] Downloaded {len(verified_files)} file(s) for {period}")
                                    _trace_md(
                                        f"[DOWNLOAD DISPATCH][TRACE] success period={period} return=EWB format={format_type} files={verified_files}"
                                    )
                                    _report(job, f"{month} {fy} | Ewaybill | Downloaded ({len(verified_files)})")
                                else:
                                    logger.warning(f"[EWB] Download not verified for {period}")
                                    _trace_md(f"[DOWNLOAD DISPATCH][TRACE] unverified period={period} return=EWB format={format_type}")
                                    _report(job, f"{month} {fy} | Ewaybill | Not verified")
                            except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                                raise
                            except Exception as e:
                                logger.warning(f"[EWB] Skipped {period}: {e}")
                                _trace_md(f"[DOWNLOAD DISPATCH][TRACE] skipped period={period} return=EWB format={format_type} err={e}")
                                _report(job, f"{month} {fy} | Ewaybill | {e}")

                        else:
                            logger.warning(f"Return type {return_type} with format {format_type} not supported in browser mode")
                            _trace_md(
                                f"[DOWNLOAD DISPATCH][TRACE] unsupported period={period} return={return_type} format={format_type}"
                            )

                    except (PortalAuthRequiredError, GSTPortalRecoveryError, DownloadStorageFullError):
                        raise
                    except Exception as e:
                        logger.error(f"Failed to download {return_type} {format_type} for {period}: {e}")
                        _trace_md(
                            f"[DOWNLOAD DISPATCH][TRACE] outer_error period={period} return={return_type} format={format_type} err={e}"
                        )

                        current_url = downloader.page.url if downloader.page else ""
                        if "accessdenied" in current_url.lower():
                            await downloader.handle_access_denied_error()
                            if tds_tcs_only:
                                await downloader.navigate_to_tds_tcs_credit_received(force_full=True)
                            else:
                                await downloader.navigate_to_returns(force_full=True)
                                await downloader.set_period_and_search(fy, quarter, month)
                            needs_re_search = False
                            continue

                        needs_re_search = True

            except Exception as e:
                logger.error(f"Failed to process period {period}: {e}")
                _trace_md(f"[DOWNLOAD DISPATCH][TRACE] period_error period={period} err={e}")
                raise

    except Exception as e:
        logger.error(f"Download process failed: {e}")
        raise

    return downloaded_files


async def run_multi_tab(
    downloader: "GSTDownloader",
    job: DownloadJob,
    tabs: int,
) -> List[str]:
    """Multi-tab downloader preserving legacy GSTDownloader behavior."""
    from Application.main_browser_automation import GSTDownloader, _trace_md

    periods = list(job.periods)
    if not periods:
        return []
    if not downloader.context:
        raise RuntimeError("Browser context is not available. Call start()/ensure_browser_started first.")

    await downloader.ensure_browser_started()
    if not downloader.page or "gst.gov.in" not in (downloader.page.url or ""):
        await downloader.navigate_to_gst_portal()

    performed_login = await ensure_portal_login(downloader)
    if not performed_login:
        logger.info("Already logged in! Proceeding with multi-tab downloads...")

    if not downloader.gstin:
        try:
            gstin, bname = await downloader.extract_gstin()
            logger.info(f"Extracted GSTIN: {gstin}, Business: {bname}")
        except Exception as e:
            logger.warning(f"Could not extract GSTIN: {e}")

    await downloader._maybe_store_client_profile_after_login()

    filtered_periods, skipped = downloader._filter_periods_by_registration(periods)
    if skipped:
        skipped_labels = ", ".join([entry.get("period", "") for entry in skipped if entry.get("period")])
        msg = f"Skipping pre-registration periods: {skipped_labels}"
        logger.warning(msg)
        _trace_md(f"[PROFILE PERIOD FILTER] {msg}")
    periods = filtered_periods
    if not periods:
        raise RuntimeError("All selected periods are before the Date of Registration; nothing to download.")

    normalized_periods: List[str] = []
    for period in periods:
        normalized = normalize_browser_period_token(period)
        if not normalized:
            raise RuntimeError(
                f"Invalid browser period format: {period}. Expected MMYYYY or FY_Quarter_Month."
            )
        normalized_periods.append(normalized)
    periods = normalized_periods

    effective_tabs = max(1, min(int(tabs), len(periods)))
    chunks = downloader._chunk_round_robin(periods, effective_tabs)
    logger.info(
        f"Multi-tab mode enabled: tabs={effective_tabs}, periods={len(periods)}, chunks={[len(c) for c in chunks]}"
    )

    workers: List[GSTDownloader] = []
    tasks: List[asyncio.Task[List[str]]] = []

    try:
        for _ in range(len(chunks)):
            page = await downloader.context.new_page()
            worker = downloader._clone_for_page(page)

            try:
                await worker.set_browser_download_dir(None)
            except Exception as e:
                logger.debug(f"Worker set_browser_download_dir failed (continuing): {e}")

            try:
                await page.goto(downloader.gst_home_url)
                await page.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception as e:
                logger.debug(f"Worker goto gst home failed (continuing): {e}")

            workers.append(worker)

        for worker, chunk in zip(workers, chunks):
            sub_job = DownloadJob(
                periods=list(chunk),
                browser_downloads=list(job.browser_downloads),
                api_return_types=[],
                download_dir=job.download_dir,
                gstin_folder=job.gstin_folder,
                item_specs=list(job.item_specs),
                item_status_callback=job.item_status_callback,
                item_tracker=job.item_tracker,
                progress_callback=job.progress_callback,
                stop_flag=job.stop_flag,
                browser_item_timeout_sec=job.browser_item_timeout_sec,
                on_browser_files_saved=job.on_browser_files_saved,
            )
            tasks.append(asyncio.create_task(run_sequential(worker, sub_job, assume_logged_in=True)))

        worker_timeout = downloader._get_tab_worker_timeout_sec_from_env(default=900)
        logger.info(f"Multi-tab global worker timeout: {worker_timeout}s")

        try:
            worker_results = await asyncio.wait_for(asyncio.gather(*tasks), timeout=float(worker_timeout))
        except asyncio.TimeoutError as e:
            logger.error(
                f"Multi-tab download timed out after {worker_timeout}s. Cancelling worker tabs. "
                f"(tabs={effective_tabs}, periods={len(periods)})"
            )
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise RuntimeError(f"Multi-tab download timed out after {worker_timeout}s") from e

        results: List[str] = []
        for part in worker_results:
            results.extend(part)
        return results

    finally:
        for t in tasks:
            if not t.done():
                t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        for w in workers:
            try:
                if w.page and not w.page.is_closed():
                    await w.page.close()
            except Exception:
                pass


async def run_downloads(downloader: "GSTDownloader", job: DownloadJob, **options: Any) -> DownloadResult:
    """Compatibility entry point for request-wide download execution."""
    from Application.downloads.request_execution import run_downloads as execute_request

    return await execute_request(downloader, job, **options)


async def _recover_current_returns_context(
    downloader: "GSTDownloader",
    fy: str,
    quarter: str,
    month: str,
) -> None:
    await downloader.navigate_to_returns(force_full=True)
    await downloader.set_period_and_search(fy, quarter, month)
