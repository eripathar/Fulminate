"""Period-level GSTR-1 browser fallback shared by API and browser-only jobs."""
from __future__ import annotations

from pathlib import Path

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from Application.downloads.browser_period_rules import normalize_browser_period_token
from Application.returns import build_return_io_context
from Application.returns.gstr1_download_page import Gstr1GenerationPending, Gstr1ZipDownloadError, download_gstr1_zip
from Application.browser_core.login import ensure_portal_login


async def run_period(downloader, job, period: str) -> list[Path]:
    token = normalize_browser_period_token(period)
    if not token:
        raise RuntimeError('GSTR-1 ZIP requires a valid return period.')
    if job.stop_flag and job.stop_flag():
        raise RuntimeError('Download stopped by user')
    fy, quarter, month = token.split('_', 2)
    tracker = job.item_tracker
    mmyyyy = downloader._period_from_fy_month(fy, month)
    if tracker:
        tracker.start(mmyyyy, 'GSTR1_zip', source='browser_fallback')
    try:
        await downloader.ensure_browser_started()
        await ensure_portal_login(downloader)
        await downloader.navigate_to_returns(force_full=True)
        await downloader.set_period_and_search(fy, quarter, month)
        if job.progress_callback:
            job.progress_callback(f'{month} {fy} | GSTR-1 ZIP | Downloading through Playwright')
        async def run():
            async with downloader._session.automation_scope():
                return await download_gstr1_zip(
                    downloader, build_return_io_context(downloader),
                    stop_check=job.stop_flag, generation=job.gstr1_browser_generation,
                )
        output = await downloader._run_with_manual_download_capture_disabled(run)
        if tracker:
            tracker.succeed(mmyyyy, 'GSTR1_zip', source='browser_fallback')
        return [Path(path) for path in output]
    except Gstr1GenerationPending:
        if tracker:
            tracker.pending(mmyyyy, 'GSTR1_zip', source='browser_fallback', message='Pending at GST')
        raise
    except (TimeoutError, PlaywrightTimeoutError):
        if tracker:
            tracker.fail(mmyyyy, 'GSTR1_zip', source='browser_fallback', error='The GSTR-1 ZIP download timed out.')
        raise
    except Gstr1ZipDownloadError as exc:
        if tracker:
            tracker.fail(mmyyyy, 'GSTR1_zip', source='browser_fallback', error=str(exc))
        raise
    except Exception:
        if tracker:
            tracker.fail(mmyyyy, 'GSTR1_zip', source='browser_fallback', error='GSTR-1 ZIP browser download failed. Retry this period.')
        raise
