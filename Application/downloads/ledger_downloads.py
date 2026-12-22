from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Awaitable, Callable, Iterable, List, Optional, Tuple

from loguru import logger
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from Application.browser_core.client_profile_store import load_profile_snapshot, registration_date_from_snapshot
from Application.browser_core.login import ensure_portal_login
from Application.downloads.item_tracking import DownloadItemTracker
from Application.path_layout import ledger_fy_dir

if TYPE_CHECKING:
    from Application.main_browser_automation import GSTDownloader


LEDGER_DOWNLOAD_TYPES = {"ECL", "ECrL", "ECRR"}


def is_ledger_download(download: Tuple[str, str]) -> bool:
    return str(download[0] or "").strip() in LEDGER_DOWNLOAD_TYPES


def _report(progress_callback: Optional[Callable[[str], None]], message: str) -> None:
    if progress_callback:
        try:
            progress_callback(message)
        except Exception:
            pass


def _registration_date(download_root: Path, gstin_folder: str) -> Optional[date]:
    snapshot = load_profile_snapshot(Path(download_root) / str(gstin_folder or "").strip())
    raw = registration_date_from_snapshot(snapshot)
    if not raw:
        return None
    token = str(raw).strip()
    try:
        return datetime.fromisoformat(token).date()
    except Exception:
        pass
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(token, fmt).date()
        except Exception:
            continue
    return None


async def run_ledger_downloads(
    downloader: "GSTDownloader",
    *,
    periods: Iterable[str],
    downloads: Iterable[Tuple[str, str]],
    download_root: Path,
    gstin_folder: str,
    progress_callback: Optional[Callable[[str], None]] = None,
    stop_flag: Optional[Callable[[], bool]] = None,
    on_files_saved: Callable[[list[str]], None] | None = None,
    on_item_timeout: Callable[[], Awaitable[None]] | None = None,
    item_tracker: DownloadItemTracker | None = None,
) -> List[str]:
    from Application.ledgers.shared.date_ranges import fy_from_date, month_period_bounds

    if not gstin_folder:
        raise RuntimeError("Ledger downloads require a resolved GSTIN folder.")

    await downloader.ensure_browser_started()
    if not downloader.page or "gst.gov.in" not in str(downloader.page.url or ""):
        await downloader.navigate_to_gst_portal()

    await ensure_portal_login(downloader)

    if not downloader.gstin:
        try:
            await downloader.extract_gstin()
        except Exception as exc:
            logger.warning(f"Could not extract GSTIN before ledger download: {exc}")

    await downloader._maybe_store_client_profile_after_login()
    registration_date = _registration_date(download_root, gstin_folder)
    today = date.today()

    ledger_periods = []
    for raw_period in periods:
        token = str(raw_period or "").strip()
        if len(token) == 6 and token.isdigit():
            ledger_periods.append(token)
    if not ledger_periods:
        raise RuntimeError("No valid monthly periods selected for ledger download.")

    saved_files: List[str] = []
    for return_type, format_type in downloads:
        if stop_flag and stop_flag():
            raise RuntimeError("Download stopped by user")
        if str(format_type or "").strip().lower() != "csv":
            logger.warning(f"Unsupported ledger format for {return_type}: {format_type}")
            continue

        for period in ledger_periods:
            if stop_flag and stop_flag():
                raise RuntimeError("Download stopped by user")

            column_key = return_type.upper()
            bounds = month_period_bounds(period, registration_date=registration_date, today=today)
            if bounds is None:
                logger.info(f"Skipping ledger month {period}: before registration date.")
                if item_tracker:
                    item_tracker.skip(period, column_key, source="browser", message="Before registration date.")
                continue
            start_date, end_date = bounds
            month_label = start_date.strftime("%b %Y")

            output_dir = ledger_fy_dir(download_root, gstin_folder, return_type, fy_from_date(start_date))
            output_dir.mkdir(parents=True, exist_ok=True)
            _report(progress_callback, f"{month_label} | {return_type} | Downloading")
            if item_tracker:
                item_tracker.start(period, column_key, source="browser")

            try:
                if return_type == "ECL":
                    paths = await downloader.download_electronic_cash_ledger(
                        start_date,
                        end_date,
                        output_dir=str(output_dir),
                        fy=fy_from_date(start_date),
                        progress_callback=progress_callback,
                    )
                elif return_type == "ECrL":
                    paths = await downloader.download_electronic_credit_ledger(
                        start_date,
                        end_date,
                        output_dir=str(output_dir),
                        fy=fy_from_date(start_date),
                        progress_callback=progress_callback,
                    )
                elif return_type == "ECRR":
                    paths = await downloader.download_electronic_credit_reversal_reclaimed(
                        start_date,
                        end_date,
                        output_dir=str(output_dir),
                        fy=fy_from_date(start_date),
                        progress_callback=progress_callback,
                    )
                else:
                    logger.warning(f"Unsupported ledger download type: {return_type}")
                    continue
            except (TimeoutError, PlaywrightTimeoutError):
                if on_item_timeout is None:
                    raise
                await on_item_timeout()
                if item_tracker:
                    item_tracker.fail(period, column_key, source="browser", error="The ledger download timed out.")
                continue

            verified = [path for path in paths if path and downloader._verify_downloaded_file(path)]
            if verified:
                saved_files.extend(verified)
                if on_files_saved is not None:
                    on_files_saved(verified)
                if item_tracker:
                    item_tracker.succeed(period, column_key, source="browser")
                _report(progress_callback, f"{month_label} | {return_type} | Downloaded")
            else:
                if item_tracker:
                    item_tracker.skip(period, column_key, source="browser", message="No records.")
                _report(progress_callback, f"{month_label} | {return_type} | No records")

    return saved_files
