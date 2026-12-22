from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from loguru import logger

from Application.sidecar.activity_service import activity_service
from Application.sidecar.folder_open import open_path_in_front
from Incometax.basic_data_plan import IncomeTaxBasicDataPlan
from Incometax.models import IncomeTaxBasicDataJobResponse, IncomeTaxDownloadedFile

BASIC_DATA_TITLE = "Income Tax Basic Dump"


class IncomeTaxBasicDataJobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}

    def get_store(self) -> dict[str, dict[str, Any]]:
        return self._jobs

    def start(
        self,
        plan: IncomeTaxBasicDataPlan,
        *,
        is_running: Callable[[], bool],
        download: Callable[..., Any],
    ) -> IncomeTaxBasicDataJobResponse:
        if not plan.items:
            return IncomeTaxBasicDataJobResponse(
                login_id=plan.login_id,
                job_id="",
                state="error",
                message="Select at least one Income Tax Basic Dump item.",
            )
        if is_running():
            return IncomeTaxBasicDataJobResponse(
                login_id=plan.login_id,
                job_id="",
                state="running",
                message="Income Tax Basic Dump is already running. Wait for the current download to finish.",
            )

        job_id = str(uuid4())
        job = {
            "task": None,
            "status": "queued",
            "message": "Income Tax Basic Dump queued.",
            "messages": ["Income Tax Basic Dump queued."],
            "files": [],
            "percent": 0,
            "plan": plan,
            "client_id": plan.client_id,
            "login_id": plan.credential_login_id,
            "session_id": plan.login_id,
            "portal_type": plan.portal_type,
            "safe_client_label": plan.safe_client_label,
        }
        self._jobs[job_id] = job

        cancel = self._cancel_callback(job_id, job)
        activity_id = activity_service.publish(
            source_type="income_tax",
            source_job_id=job_id,
            title=BASIC_DATA_TITLE,
            status="queued",
            percent=0,
            message="Queued selected items: " + ", ".join(plan.item_labels),
            cancel=cancel,
            **self._activity_identity(plan),
        )
        job["activity_id"] = activity_id

        async def _run() -> None:
            await self._run_job(job_id, job, plan, download, cancel)

        task = asyncio.create_task(_run())
        job["task"] = task
        return IncomeTaxBasicDataJobResponse(
            login_id=plan.login_id,
            job_id=job_id,
            activity_id=activity_id,
            state="queued",
            message="Income Tax Basic Dump started. Track or stop it from Activity Center.",
        )

    def cancel(self, job_id: str) -> dict[str, bool]:
        job = self._jobs.get(str(job_id or "").strip())
        if job is None:
            return {"cancelled": False}
        return self._cancel_job(str(job_id), job)

    def response(self, job_id: str) -> IncomeTaxBasicDataJobResponse | None:
        job = self._jobs.get(str(job_id or "").strip())
        if job is None:
            return None
        plan = job.get("plan")
        return IncomeTaxBasicDataJobResponse(
            login_id=getattr(plan, "login_id", ""),
            job_id=str(job_id),
            activity_id=str(job.get("activity_id") or ""),
            state=self._response_state(str(job.get("status") or "")),
            message=str(job.get("message") or ""),
        )

    async def _run_job(
        self,
        job_id: str,
        job: dict[str, Any],
        plan: IncomeTaxBasicDataPlan,
        download: Callable[..., Any],
        cancel: Callable[[], dict[str, bool]],
    ) -> None:
        def progress(message: str, percent: int) -> None:
            self._update(job, status="running", message=message, percent=percent)
            activity_service.publish(
                source_type="income_tax",
                source_job_id=job_id,
                title=BASIC_DATA_TITLE,
                status="running",
                percent=percent,
                message=message,
                cancel=cancel,
                **self._activity_identity(plan),
            )

        try:
            self._update(job, status="running", message="Checking Income Tax browser session.", percent=5)
            activity_service.publish(
                source_type="income_tax",
                source_job_id=job_id,
                title=BASIC_DATA_TITLE,
                status="running",
                percent=5,
                message=job["message"],
                cancel=cancel,
                **self._activity_identity(plan),
            )
            result = await download(
                plan.login_id,
                plan.assessment_year,
                list(plan.items),
                progress_callback=progress,
            )
            files = list(getattr(result, "files", []) or [])
            job["files"] = files
            self._update(job, message=str(getattr(result, "message", "") or "Income Tax Basic Dump finished."))
            status, percent = self._activity_status(str(getattr(result, "state", "") or "error"))
            self._update(job, status=status, percent=percent)
            activity_service.publish(
                source_type="income_tax",
                source_job_id=job_id,
                title=BASIC_DATA_TITLE,
                status=status,
                percent=percent,
                message=job["message"],
                notify=True,
                open_folder=self._open_folder_callback(files),
                **self._activity_identity(plan),
            )
        except asyncio.CancelledError:
            self._update(
                job,
                status="cancelled",
                message="Income Tax Basic Dump stopped by user.",
                percent=100,
            )
            activity_service.publish(
                source_type="income_tax",
                source_job_id=job_id,
                title=BASIC_DATA_TITLE,
                status="cancelled",
                percent=100,
                message=job["message"],
                notify=True,
                **self._activity_identity(plan),
            )
        except Exception:
            logger.exception("Income Tax Basic Dump background job failed")
            self._update(
                job,
                status="failed",
                message="Income Tax Basic Dump failed. Check the progress log for the last portal action.",
                percent=100,
            )
            activity_service.publish(
                source_type="income_tax",
                source_job_id=job_id,
                title=BASIC_DATA_TITLE,
                status="failed",
                percent=100,
                message=job["message"],
                notify=True,
                **self._activity_identity(plan),
            )

    def _cancel_callback(self, job_id: str, job: dict[str, Any]) -> Callable[[], dict[str, bool]]:
        return lambda: self._cancel_job(job_id, job)

    def _cancel_job(self, job_id: str, job: dict[str, Any]) -> dict[str, bool]:
        task = job.get("task")
        if task is not None and not task.done():
            task.cancel()
        self._update(job, status="cancelled", message="Income Tax Basic Dump stopped by user.", percent=100)
        activity_service.publish(
            source_type="income_tax",
            source_job_id=job_id,
            title=BASIC_DATA_TITLE,
            status="cancelled",
            percent=100,
            message=job["message"],
            notify=True,
            **self._activity_identity(job["plan"]),
        )
        return {"cancelled": True}

    @staticmethod
    def _activity_status(result_state: str) -> tuple[str, int]:
        if result_state == "completed":
            return "succeeded", 100
        if result_state in {"partial", "manual_action_required", "running"}:
            return "action_required", 75 if result_state != "running" else 100
        return "failed", 100

    @staticmethod
    def _activity_identity(plan: IncomeTaxBasicDataPlan) -> dict[str, str]:
        return {
            "client_id": plan.client_id,
            "portal_type": plan.portal_type,
            "safe_client_label": plan.safe_client_label,
        }

    @staticmethod
    def _response_state(status: str) -> str:
        if status in {"queued", "running", "action_required", "succeeded", "failed", "cancelled"}:
            return status
        return "error"

    @staticmethod
    def _open_folder_callback(files: list[IncomeTaxDownloadedFile]) -> Callable[[], None] | None:
        if not files:
            return None
        folder = Path(files[0].path).expanduser().resolve().parent
        return lambda folder=folder: open_path_in_front(folder)

    @staticmethod
    def _update(
        job: dict[str, Any],
        *,
        status: str | None = None,
        message: str | None = None,
        percent: int | None = None,
    ) -> None:
        if status is not None:
            job["status"] = status
        if percent is not None:
            job["percent"] = max(0, min(100, int(percent)))
        if message is not None:
            job["message"] = message
            messages = list(job.get("messages") or [])
            if not messages or messages[-1] != message:
                job["messages"] = [*messages, message][-100:]


basic_data_jobs = IncomeTaxBasicDataJobStore()
