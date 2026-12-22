from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from Application.tool_runtime.artifact_validation import existing_artifact_is_valid
from Application.tool_runtime.client_directory import ClientDirectory
from Application.tool_runtime.handler_result import HandlerResult
from Application.modules.registry import get_module_registry
from Application.downloads.availability_catalog import (
    DIRECT_API_UNAVAILABLE, DOWNLOAD_MATRIX_COLUMNS, requires_direct_api,
)
from Application.downloads.item_tracking import item_key

_ARTIFACT_DOWNLOADS = {
    column.key.lower(): (column.key, column.browser_download, column.api_return_type)
    for column in DOWNLOAD_MATRIX_COLUMNS if column.actionable and column.key != "GSTR2X_pdf"
}
_ACTION_REQUIRED_MARKERS = (
    "captcha",
    "password",
    "login",
    "browser is closed",
    "manual",
    "session",
)
_TRANSIENT_MARKERS = (
    "timeout",
    "timed out",
    "temporarily unavailable",
    "connection reset",
    "connection refused",
    "network",
    "navigation",
    "download not verified",
    "verify failed",
)
_IDENTITY_MISMATCH_MARKERS = (
    "does not match",
    "wrong gst registration",
    "identity mismatch",
)
_GSTR2B_NOT_GENERATED_MARKERS = (
    "no record for gstr 2b",
    "gstr 2b for current return period is not generated",
)
PORTAL_CONNECT_TIMEOUT_SECONDS = 60


def _committed_item_status(job, item: Any) -> str:
    item_status = item.get("status") if isinstance(item, dict) else getattr(item, "status", None)
    if item_status == "success" and job.files_downloaded > 0 and not job.index_error:
        return "succeeded"
    if item_status == "skipped":
        return "skipped_existing"
    if job.status == "stopped":
        return "cancelled"
    if item_status == "pending":
        return "pending"
    return "failed"


def _detail(exc: Exception) -> str:
    detail = getattr(exc, "detail", None)
    return str(detail if detail is not None else exc).strip()


def _safe_message(message: str, client: Any) -> str:
    if client is not None:
        for sensitive in (client.username, client.name, client.gstin):
            if sensitive:
                message = message.replace(sensitive, "this client")
    return message


def _failure_metadata(message: str) -> tuple[str, bool, str]:
    lowered = message.lower()
    if any(marker in lowered for marker in _IDENTITY_MISMATCH_MARKERS):
        return "failed", False, "portal_identity_mismatch"
    if any(marker in lowered for marker in _GSTR2B_NOT_GENERATED_MARKERS):
        return "failed", False, "gstr2b_not_generated"
    if any(marker in lowered for marker in _ACTION_REQUIRED_MARKERS):
        return "action_required", False, "client_session_required"
    if any(marker in lowered for marker in _TRANSIENT_MARKERS):
        return "failed", True, "transient_portal_error"
    return "failed", False, "download_failed"


class DownloadToolAdapter:
    def __init__(self, clients: ClientDirectory) -> None:
        self.clients = clients
        self._portal_jobs: dict[str, str] = {}

    async def cancel(self, task_id: str) -> None:
        job_id = self._portal_jobs.get(task_id)
        if not job_id:
            return
        from Application.sidecar.routes.download import job_status, stop_job

        await stop_job(job_id)
        for _attempt in range(120):
            status = await job_status(job_id)
            if status.status not in {"running", "background"}:
                return
            await asyncio.sleep(0.25)
        raise TimeoutError("The GST portal job did not stop within 30 seconds.")

    async def run_target(
        self,
        *,
        task_id: str,
        client_id: str,
        periods: tuple[str, ...],
        artifacts: tuple[str, ...],
        overwrite: bool,
        login_id: str,
        portal_type: str,
        expected_identifier: str = "",
        progress_callback: Callable[[str], Awaitable[None]] | None = None,
        defer_browser_gstr1: bool = False,
        item_completed: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> HandlerResult:
        from Application.sidecar.models import (
            DownloadSelectionExistingFileRequest,
            DownloadSelectionItemRequest,
            DownloadStartRequest,
            DownloadsConnectRequest,
        )
        from Application.sidecar.routes.download import get_job_store, job_status, start_prepared_download
        from Application.sidecar.routes.downloads import connect_downloads
        from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
        from Application.sidecar.downloads_runtime import get_downloads_runtime

        client = None
        published: set[str] = set()

        async def publish_indexed_items() -> None:
            if item_completed is None:
                return
            job = get_job_store().get(self._portal_jobs.get(task_id, ""), {})
            indexed = getattr(job.get("indexed_result"), "item_results", {})
            for period in periods:
                for artifact in artifacts:
                    key = item_key(period, _ARTIFACT_DOWNLOADS[artifact][0])
                    if key in published or indexed.get(key, {}).get("status") != "success":
                        continue
                    await item_completed(period, artifact)
                    published.add(key)

        try:
            client = await self.clients.by_id(client_id)
            if portal_type != "GST" or not login_id:
                return HandlerResult(
                    "failed",
                    "The prepared run does not contain a valid GST portal identity.",
                    error_code="invalid_portal_target",
                )
            saved_login = next(
                (item for item in client.logins if item.login_id == login_id),
                None,
            )
            if (
                saved_login is None
                or not expected_identifier
                or saved_login.identifier_value != expected_identifier
            ):
                return HandlerResult(
                    "failed",
                    "The saved GST registration changed after approval; prepare this request again.",
                    error_code="portal_identity_mismatch",
                )
            api_integration = (get_module_registry().load_interaction("download-api")
                               if any(_ARTIFACT_DOWNLOADS[artifact][2] for artifact in artifacts) else None)
            direct_api = api_integration is not None
            unsupported = {artifact for artifact in artifacts
                           if not direct_api and requires_direct_api(_ARTIFACT_DOWNLOADS[artifact][2])}
            artifact_statuses = {f"{artifact}:{period}": "unavailable"
                                 for artifact in unsupported for period in periods}
            artifact_messages = dict.fromkeys(artifact_statuses, DIRECT_API_UNAVAILABLE)
            if unsupported and all(artifact in unsupported for artifact in artifacts):
                return HandlerResult("failed", DIRECT_API_UNAVAILABLE, {
                    "item_status": "unavailable", "unavailable_count": len(artifact_statuses),
                    "artifact_statuses": artifact_statuses, "artifact_messages": artifact_messages,
                })
            try:
                connected = await asyncio.wait_for(
                    connect_downloads(
                        DownloadsConnectRequest(
                            client_id=client_id,
                            login_id=login_id,
                            gstin=expected_identifier,
                        )
                    ),
                    timeout=PORTAL_CONNECT_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                return HandlerResult(
                    "action_required",
                    "GST portal login needs attention. Complete sign-in or CAPTCHA, then retry this item.",
                    error_code="portal_login_timeout",
                )
            matrix = get_downloads_runtime(
                resolve_default_download_dir(resolve_app_root())
            ).get_matrix_payload(
                gstin_folder=connected.gstin_folder,
                gstin=connected.gstin,
            )
            rows = {
                str(row.get("period", "")): row
                for year in matrix.get("financial_years", [])
                for row in year.get("rows", [])
            }
            selected_items: list[DownloadSelectionItemRequest] = []
            browser_downloads: list[list[str]] = []
            api_return_types: list[str] = []
            skipped_existing = 0
            client_root = (
                resolve_default_download_dir(resolve_app_root()) / connected.gstin_folder
            )
            for period in periods:
                row = rows.get(period, {})
                cells = row.get("cells", {})
                for artifact in artifacts:
                    if artifact in unsupported:
                        continue
                    column_key, browser_download, api_return = _ARTIFACT_DOWNLOADS[artifact]
                    cell = cells.get(column_key)
                    if not cell or bool(cell.get("disabled")) or not bool(cell.get("actionable")):
                        artifact_statuses[f"{artifact}:{period}"] = "unavailable"
                        continue
                    state = str(cell.get("state", "missing"))
                    files = (cell.get("meta") or {}).get("files", [])
                    if state == "available" and not overwrite:
                        if existing_artifact_is_valid(
                            artifact,
                            period,
                            (str(item.get("file_path", "")) for item in files),
                            client_root=client_root,
                        ):
                            skipped_existing += 1
                            artifact_statuses[f"{artifact}:{period}"] = "skipped_existing"
                            continue
                        state = "corrupt"
                    selected_items.append(
                        DownloadSelectionItemRequest(
                            period=period,
                            column_key=column_key,
                            state=state,
                            existing_files=[
                                DownloadSelectionExistingFileRequest(
                                    file_path=str(item.get("file_path", "")),
                                    file_name=str(item.get("file_name", "")),
                                    file_size_bytes=int(item.get("file_size_bytes", 0) or 0),
                                    health_state=str(item.get("health_state", "")),
                                )
                                for item in files
                            ],
                        )
                    )
                    if browser_download and list(browser_download) not in browser_downloads:
                        browser_downloads.append(list(browser_download))
                    if api_return and api_return not in api_return_types:
                        api_return_types.append(api_return)
            if not selected_items:
                unavailable_count = sum(state == "unavailable" for state in artifact_statuses.values())
                if unavailable_count:
                    return HandlerResult("completed_with_issues" if skipped_existing else "failed",
                        "Some requested formats or periods are unavailable." if skipped_existing
                        else "Requested return artifacts are unavailable for the selected period.",
                        {"skipped_existing": skipped_existing, "unavailable_count": unavailable_count,
                         "item_status": "unavailable", "artifact_statuses": artifact_statuses,
                         "artifact_messages": artifact_messages})
                return HandlerResult("succeeded", "Requested files are already available.",
                    {"skipped_existing": skipped_existing, "item_status": "skipped_existing", "artifact_statuses": artifact_statuses})

            if item_completed is not None and "GSTR1" in api_return_types:
                api_return_types.remove("GSTR1")
                api_return_types.insert(0, "GSTR1")
            started = await start_prepared_download(
                DownloadStartRequest(
                    session_id=connected.session_id,
                    periods=list(periods),
                    browser_downloads=browser_downloads,
                    api_return_types=api_return_types,
                    selected_items=selected_items,
                    conflict_action="overwrite" if overwrite else "skip",
                    background_mode="detach" if item_completed is not None else "wait",
                    gstr1_browser_generation="defer" if defer_browser_gstr1 and not direct_api else "wait",
                ),
                on_started=lambda job_id: self._portal_jobs.__setitem__(task_id, job_id),
                api_integration=api_integration,
            )
            self._portal_jobs[task_id] = started.job_id
            if artifacts == ("gstr1_zip",) and progress_callback is not None:
                await progress_callback(
                    "GSTR-1 ZIP is being generated by the GST portal; polling for availability."
                )
            status = started
            last_progress = ""
            while status.status in {"running", "background"}:
                await asyncio.sleep(0.9)
                status = await job_status(started.job_id)
                await publish_indexed_items()
                progress = str(status.message or "").strip()
                if progress and progress != last_progress and progress_callback is not None:
                    last_progress = progress
                    await progress_callback(progress)
            for artifact in artifacts:
                for period in periods:
                    key = f"{artifact}:{period}"
                    if key not in artifact_statuses:
                        item = status.item_results.get(item_key(period, _ARTIFACT_DOWNLOADS[artifact][0]), {})
                        artifact_statuses[key] = _committed_item_status(status, item)
                        detail = item if isinstance(item, dict) else item.model_dump()
                        artifact_messages[key] = _safe_message(
                            str(detail.get("error") or detail.get("message") or status.message), client
                        )
            result: dict[str, Any] = {
                "artifact_statuses": artifact_statuses,
                "artifact_messages": artifact_messages,
                "downloaded": int(status.stats.downloaded if status.stats else status.files_downloaded),
                "skipped_existing": skipped_existing + int(status.stats.skipped_existing if status.stats else 0),
                "failed": int(status.stats.failed if status.stats else len(status.errors)),
                "unavailable_count": sum(state == "unavailable" for state in artifact_statuses.values()),
            }
            if status.status == "stopped":
                return HandlerResult("cancelled", "Download was cancelled.", result)
            if status.status != "done" or status.errors or result["failed"]:
                message = str(status.errors[0] if status.errors else status.message or "Download failed.")
                if status.index_error:
                    return HandlerResult("failed", message, result, error_code=status.index_error, retryable=False)
                failure_status, retryable, error_code = _failure_metadata(message)
                return HandlerResult(
                    failure_status,
                    message,
                    result,
                    error_code=error_code,
                    retryable=retryable,
                )
            states = set(artifact_statuses.values())
            if "pending" in states or result["unavailable_count"]:
                return HandlerResult("completed_with_issues",
                    "Some returns are still pending at GST." if not result["unavailable_count"]
                    else "Some requested downloads are unavailable.", result)
            if "failed" in states:
                if states.intersection({"succeeded", "skipped_existing"}):
                    return HandlerResult("completed_with_issues", "Some requested downloads could not be verified.", result)
                return HandlerResult("failed", "No requested downloads were verified.", result)
            return HandlerResult("succeeded", status.message or "Download complete.", result)
        except asyncio.CancelledError:
            await self.cancel(task_id)
            await publish_indexed_items()
            raise
        except Exception as exc:
            message = _safe_message(_detail(exc) or "Download could not start.", client)
            status, retryable, error_code = _failure_metadata(message)
            return HandlerResult(
                status,
                message,
                error_code=error_code,
                retryable=retryable,
            )
        finally:
            self._portal_jobs.pop(task_id, None)
