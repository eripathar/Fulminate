from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Callable, List, Sequence, Tuple

from loguru import logger

from Application.business_rules.period_rules import (
    format_period_label,
    normalize_browser_period_token,
    sort_periods_fiscal,
)
from Application.constants import GSTIN_PATTERN, MONTH_ABBR
from Application.browser_core.login import ensure_portal_login
from Application.browser_core.gst_session_identity import verify_active_gst_identity
from Application.processing.clients.folders import resolve_existing_folder_for_gstin


_GSTIN_RE = re.compile(GSTIN_PATTERN)


def _prepare_job_periods(
    periods: Sequence[str],
    browser_downloads: Sequence[Tuple[str, str]],
) -> List[str]:
    """Normalize browser jobs to FY_Quarter_Month while leaving API-only jobs unchanged."""
    prepared = [str(period or "").strip() for period in periods]
    if not browser_downloads:
        return prepared

    normalized: List[str] = []
    invalid: List[str] = []
    for period in prepared:
        browser_period = normalize_browser_period_token(period)
        if browser_period:
            normalized.append(browser_period)
        else:
            invalid.append(period)

    if invalid:
        sample = ", ".join(invalid[:3])
        raise RuntimeError(
            f"Invalid browser period format: {sample}. Expected MMYYYY or FY_Quarter_Month."
        )

    return normalized


def _bootstrap_login_client_folder(download_dir: Path, gstin: str) -> str:
    """Create or reuse the root GSTIN folder immediately after a successful login."""
    normalized_gstin = str(gstin or "").strip().upper()
    if not _GSTIN_RE.fullmatch(normalized_gstin):
        raise RuntimeError("GSTIN extraction returned an invalid GSTIN")

    existing_folder = resolve_existing_folder_for_gstin(Path(download_dir), normalized_gstin)
    folder_name = existing_folder or normalized_gstin
    (Path(download_dir) / folder_name).mkdir(parents=True, exist_ok=True)
    return folder_name


def _format_period_label(period: str) -> str:
    return format_period_label(period)


def _sort_periods(periods: Sequence[str]) -> list[str]:
    return sort_periods_fiscal(periods)


async def ensure_logged_in_downloader(
    *,
    downloader_ref,
    username: str,
    password: str,
    download_dir: Path,
    browser_choice: str,
    use_system_edge: bool,
    captcha_prompt_callback,
    download_notify_callback,
    report_cb: Callable[[str], None],
    seed_gstin: str = "",
    seed_gstin_folder: str = "",
):
    from Application.main_browser_automation import GSTDownloader

    downloader = downloader_ref()
    if not downloader:
        downloader = GSTDownloader(
            download_dir=str(download_dir),
            username=username,
            password=password,
            captcha_prompt_callback=captcha_prompt_callback,
            browser_choice=browser_choice,
            use_system_edge=use_system_edge,
            download_notify_callback=download_notify_callback,
        )
    else:
        downloader.username = username
        downloader.password = password
        downloader.download_dir = download_dir
        downloader.browser_choice = str(browser_choice or "pw").strip().lower()
        downloader.use_system_edge = downloader.browser_choice == "edge"
        await downloader._restore_default_download_dir()  # type: ignore[attr-defined]

    # Seed known client identity from UI selection so profile capture can still run
    # if API GSTIN extraction is temporarily unavailable.
    if seed_gstin and not getattr(downloader, "gstin", None):
        downloader.gstin = str(seed_gstin).strip()
    if seed_gstin_folder and not getattr(downloader, "gstin_folder", None):
        downloader.gstin_folder = str(seed_gstin_folder).strip()

    await downloader.ensure_browser_started()

    await ensure_portal_login(
        downloader,
        require_running_browser=True,
        report_cb=report_cb,
    )

    gstin = None
    gstin_folder = None
    try:
        extracted_gstin, _trade_name = await downloader.extract_gstin()
        normalized_extracted = str(extracted_gstin or "").strip().upper()
        normalized_seed = str(seed_gstin or "").strip().upper()
        gstin = normalized_extracted if _GSTIN_RE.fullmatch(normalized_extracted) else normalized_seed
        if normalized_seed:
            await verify_active_gst_identity(downloader, normalized_seed)
            gstin = normalized_seed
        gstin_folder = _bootstrap_login_client_folder(download_dir, gstin)
        downloader.gstin = gstin
        downloader.gstin_folder = gstin_folder
        await downloader._restore_default_download_dir()  # type: ignore[attr-defined]
        report_cb(f"Client folder ready: {gstin_folder}")
    except Exception as exc:
        logger.warning(f"Unable to extract GSTIN after login: {exc}")
        report_cb(f"GSTIN folder setup failed: {type(exc).__name__}")
        raise RuntimeError(f"GSTIN folder setup failed: {exc}") from exc

    return downloader, gstin, gstin_folder


async def run_downloads_async(
    *,
    periods: Sequence[str],
    browser_downloads: Sequence[Tuple[str, str]],
    api_return_types: Sequence[str],
    username: str,
    password: str,
    download_dir: Path,
    browser_choice: str,
    use_system_edge: bool,
    downloader_ref,
    set_downloader,
    captcha_prompt_callback,
    download_notify_callback,
    prompt_2b_playwright_fallback_callback=None,
    notify_gstr2b_unavailable_callback=None,
    report_cb: Callable[[str], None],
    stop_flag: Callable[[], bool] | None = None,
    use_sidecar: bool = False,
    seed_gstin: str = "",
    seed_gstin_folder: str = "",
) -> List[Path]:
    from Application.returns.gstr2b_download_page import (
        consume_gstr2b_unavailable_periods,
        reset_gstr2b_unavailable_periods,
    )

    reset_gstr2b_unavailable_periods()
    job_periods = _prepare_job_periods(periods, browser_downloads)

    if use_sidecar:
        from Application.sidecar.client import SidecarClient

        report_cb("Using sidecar download engine")
        client = SidecarClient()
        job_id = ""
        last_message = ""
        try:
            await client.ensure_server()
            await client.create_session(
                username=username,
                password=password,
                download_dir=str(download_dir),
                browser_choice=browser_choice,
                use_system_edge=use_system_edge,
            )
            await client.login()
            job_id = await client.start_download(
                periods=list(job_periods),
                browser_downloads=[list(item) for item in browser_downloads],
                api_return_types=list(api_return_types),
            )
            while True:
                status = await client.get_job_status(job_id)
                status_name = str(status.get("status", "running"))
                message = str(status.get("message") or "").strip()
                if message and message != last_message:
                    report_cb(message)
                    last_message = message
                if status_name in {"done", "error", "stopped"}:
                    if status_name != "done":
                        errors = status.get("errors") or []
                        err_text = "; ".join(str(e) for e in errors if e)
                        if not err_text:
                            err_text = message or f"Sidecar download {status_name}"
                        raise RuntimeError(err_text)
                    files = [Path(str(p)) for p in (status.get("files") or []) if str(p)]
                    return files
                await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            if job_id:
                try:
                    await client.stop_job(job_id)
                except Exception:
                    pass
            raise
        finally:
            await client.close()

    downloader, _gstin, gstin_folder = await ensure_logged_in_downloader(
        downloader_ref=downloader_ref,
        username=username,
        password=password,
        download_dir=download_dir,
        browser_choice=browser_choice,
        use_system_edge=use_system_edge,
        captcha_prompt_callback=captcha_prompt_callback,
        download_notify_callback=download_notify_callback,
        report_cb=report_cb,
        seed_gstin=seed_gstin,
        seed_gstin_folder=seed_gstin_folder,
    )
    set_downloader(downloader)

    from Application.orchestrator import DownloadJob, run_downloads

    job = DownloadJob(
        periods=list(job_periods),
        browser_downloads=list(browser_downloads),
        api_return_types=list(api_return_types),
        download_dir=download_dir,
        gstin_folder=str(gstin_folder or getattr(downloader, "gstin_folder", "") or ""),
        progress_callback=report_cb,
        stop_flag=stop_flag,
        prompt_2b_playwright_fallback=prompt_2b_playwright_fallback_callback,
    )

    result = await run_downloads(downloader, job)
    if not result.success:
        raise RuntimeError(result.message or (result.errors[0] if result.errors else "Download failed"))
    missing_2b = consume_gstr2b_unavailable_periods()
    if missing_2b:
        missing_periods = _sort_periods(missing_2b.keys())
        report_cb(
            "GSTR 2B not available / not generated yet for: "
            + ", ".join(_format_period_label(period) for period in missing_periods)
        )
        if notify_gstr2b_unavailable_callback is not None:
            notify_gstr2b_unavailable_callback(dict(missing_2b))
    return result.files
