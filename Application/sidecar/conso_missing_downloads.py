from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable, Dict, List, Sequence, Tuple

from Application.browser_core.gst_session_identity import verify_active_gst_identity
from Application.browser_core.login import ensure_portal_login
from Application.business_rules.gstin_validation import normalize_gstin
from Application.business_rules.period_rules import normalize_browser_period_token
from Application.business_rules.optional_action_rules import conso_available_actions
from Application.business_workflows.processing_launch_workflow import build_missing_download_runs
from Application.direct_api_capability import is_direct_api_available
from Application.modules.registry import has_module
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.resource_coordination import ResourceKey, local_resource_coordinator
from Application.sidecar.session_store import get_session, get_session_target
from Application.tool_runtime.client_directory import ClientDirectory


async def wait_for_missing_action(
    job: dict,
    missing: Dict[str, List[str]],
    *,
    prompt_message: str = "Waiting for missing-data action...",
) -> str:
    job["input_prompt"] = None
    job["missing_payload"] = missing
    installed = dict(job.get("installed_modules") or {})
    job["available_actions"] = conso_available_actions(
        missing,
        download_pw=bool(installed.get("download-pw")),
        download_api=bool(installed.get("download-api")),
        allow_proceed=True,
    )
    job["status"] = "awaiting_input"
    job["awaiting_action"] = None
    event = asyncio.Event()
    job["awaiting_event"] = event
    message = str(prompt_message or "").strip()
    if message:
        job.setdefault("messages", []).append(message)
    await event.wait()
    action = str(job.get("awaiting_action") or "cancel").strip().lower() or "cancel"
    job["status"] = "running"
    job["missing_payload"] = None
    job["available_actions"] = []
    job["awaiting_event"] = asyncio.Event()
    return action


async def wait_for_job_action(
    job: dict, *, prompt: dict, actions: Sequence[str], message: str,
) -> str:
    """Pause a Conso job for a typed, non-download workflow decision."""
    job["missing_payload"] = None
    job["input_prompt"] = prompt
    job["available_actions"] = list(actions)
    job["status"] = "awaiting_input"
    job["awaiting_action"] = None
    event = asyncio.Event()
    job["awaiting_event"] = event
    if message:
        job.setdefault("messages", []).append(message)
    await event.wait()
    action = str(job.get("awaiting_action") or "cancel").strip().lower() or "cancel"
    job["status"] = "running"
    job["input_prompt"] = None
    job["available_actions"] = []
    job["awaiting_event"] = asyncio.Event()
    return action


async def download_missing_returns(
    *,
    session_id: str,
    download_dir: Path,
    gstin_folder: str,
    missing: Dict[str, List[str]],
    action: str,
    report_cb: Callable[[str], None],
) -> None:
    if not has_module("download-pw"):
        raise RuntimeError("Portal Downloads module is not installed.")
    # Portal Downloads is optional.  Import its implementation only after the
    # registry has confirmed it is available, so Conso can start in builds
    # that omit the module.
    from Application.orchestrator import DownloadJob, run_downloads

    downloader = get_session(session_id)
    target = get_session_target(session_id)
    if downloader is None or target is None:
        raise RuntimeError("Portal session not found. Use Portal Login, then choose the download action again.")
    client_id, login_id, portal_type = target
    client = await ClientDirectory().by_id(client_id)
    expected_gstin = normalize_gstin(extract_gstin_from_folder(gstin_folder))
    if not expected_gstin or normalize_gstin(client.gstin) != expected_gstin:
        raise RuntimeError("The selected consolidation folder does not match the saved GST client.")

    resource = await local_resource_coordinator.acquire(
        ResourceKey.portal(login_id, portal_type)
    )
    async with resource:
        runs = build_missing_download_runs(action, missing)
        for run in runs:
            if not run.periods or (not run.browser_downloads and not run.api_return_types):
                continue
            can_fallback = bool({"GSTR1", "GSTR2B"} & {
                str(item or "").strip().upper() for item in run.api_return_types
            })
            if (
                not run.browser_downloads
                and run.api_return_types
                and not is_direct_api_available()
                and not can_fallback
            ):
                continue
            await ensure_logged_in_downloader(
                downloader=downloader,
                download_dir=download_dir,
                gstin_folder=gstin_folder,
                expected_gstin=expected_gstin,
                report_cb=report_cb,
            )
            report_cb(f"Downloading missing returns for periods: {', '.join(run.periods)}")
            result = await run_downloads(
                downloader,
                DownloadJob(
                    periods=prepare_job_periods(run.periods, run.browser_downloads),
                    browser_downloads=list(run.browser_downloads),
                    api_return_types=list(run.api_return_types),
                    download_dir=download_dir,
                    gstin_folder=gstin_folder,
                    progress_callback=report_cb,
                    stop_flag=lambda: False,
                ),
            )
            if not result.success:
                raise RuntimeError(
                    result.message or (result.errors[0] if result.errors else "Missing download failed")
                )
            if ("GSTR3B", "sysgen_pdf") in run.browser_downloads:
                from Application.downloads.index.register_saved_files import register_saved_files
                from Application.processing.parsers.sysgen_record import is_sysgen_filename

                sysgen_pdfs = [Path(path) for path in result.files if is_sysgen_filename(Path(path))]
                if sysgen_pdfs:
                    await asyncio.to_thread(
                        register_saved_files, download_dir, gstin_folder, sysgen_pdfs,
                        expected_items={(period, "GSTR3B_sysgen_pdf") for period in run.periods},
                    )
            report_cb(f"Missing download complete: {len(result.files or [])} file(s)")


async def ensure_logged_in_downloader(
    *, downloader, download_dir: Path, gstin_folder: str,
    expected_gstin: str, report_cb: Callable[[str], None],
) -> None:
    downloader.download_dir = download_dir
    downloader._base_download_dir = download_dir
    if not downloader.is_browser_running():
        raise RuntimeError(
            "Portal browser is closed. Click GST Portal to reopen, then choose the download action again."
        )
    await ensure_portal_login(
        downloader,
        require_running_browser=True,
        report_cb=report_cb,
    )
    await verify_active_gst_identity(downloader, expected_gstin)
    if gstin_folder and not getattr(downloader, "gstin_folder", None):
        downloader.gstin_folder = str(gstin_folder).strip()


def prepare_job_periods(
    periods: Sequence[str], browser_downloads: Sequence[Tuple[str, str]]
) -> List[str]:
    prepared = [str(period or "").strip() for period in periods]
    if not browser_downloads:
        return prepared
    normalized: List[str] = []
    invalid: List[str] = []
    for period in prepared:
        browser_period = normalize_browser_period_token(period)
        (normalized if browser_period else invalid).append(browser_period or period)
    if invalid:
        raise RuntimeError(
            f"Invalid browser period format: {', '.join(invalid[:3])}. Expected MMYYYY or FY_Quarter_Month."
        )
    return normalized
