from __future__ import annotations

import asyncio

from fastapi import HTTPException

from Application.tool_runtime.handler_result import HandlerResult


class NoticeToolHandlers:
    async def fetch_notices(
        self, call, *, task_id: str, client_id: str, target=None, progress_callback=None, **_kwargs
    ) -> HandlerResult:
        from types import SimpleNamespace
        from Application.sidecar.notice_sync_jobs import start_notice_sync
        from Application.sidecar.routes.notices_portal import _SYNC_JOBS
        from Application.tool_runtime.notice_tools import sync_completion_summary

        frozen_error = await self._verify_frozen_gst_target(client_id=client_id, target=target)
        if frozen_error is not None:
            return frozen_error
        try:
            record = await self.store.get_task(task_id)
            source_label = ""
            if record is not None and record.source == "mcp":
                from Application.sidecar.activity_service import mcp_source_label
                source_label = mcp_source_label(record.caller_label)
            started = await start_notice_sync(
                SimpleNamespace(client_id=client_id, session_id="", mode="basic"),
                jobs=_SYNC_JOBS,
                source_label=source_label,
            )
            job = _SYNC_JOBS[started["job_id"]]
            await job["task"]
            if job.get("status") == "done":
                return HandlerResult(
                    "succeeded",
                    "Basic notice sync completed.",
                    sync_completion_summary(job, client_id=client_id),
                )
            if job.get("status") == "stopped":
                return HandlerResult("cancelled", "Basic notice sync was stopped.")
            return HandlerResult("failed", str((job.get("messages") or ["Basic notice sync failed."])[-1]))
        except HTTPException as exc:
            return HandlerResult("action_required" if exc.status_code in {401, 409} else "failed", str(exc.detail))

    async def _verify_frozen_gst_target(self, *, client_id: str, target) -> HandlerResult | None:
        """Refuse portal work when a saved registration changed after review."""
        if target is None or target.portal_type != "GST" or not target.login_id:
            return HandlerResult("action_required", "A saved GST login is required.")
        client = await self.clients.by_id(client_id)
        login = next((item for item in client.logins if item.login_id == target.login_id), None)
        if login is None or login.identifier_value != target.identifier_value:
            return HandlerResult(
                "failed",
                "The saved GST registration changed after approval; prepare this request again.",
                error_code="portal_identity_mismatch",
            )
        return None

    async def _sync_application_basic(self, call, *, client_id: str, target, application_type: str) -> HandlerResult:
        frozen_error = await self._verify_frozen_gst_target(client_id=client_id, target=target)
        if frozen_error is not None:
            return frozen_error
        from Application.sidecar.routes.appeals import SyncRequest, _JOBS, start_sync

        months = [f"{period[2:]}-{period[:2]}" for period in call.periods]
        date_range = dict(call.arguments.get("date_range") or {})
        try:
            started = await start_sync(SyncRequest(
                client_id=client_id,
                application_type=application_type,
                months=months if not date_range else [],
                start_date=date_range.get("start_date"),
                end_date=date_range.get("end_date"),
            ))
            job = _JOBS[str(started["job_id"])]
            await job["task"]
            if job.get("status") == "done":
                return HandlerResult("succeeded", f"{application_type.upper()} Basic sync completed.", {
                    "completed_periods": list(job.get("completed_months", ())),
                })
            if job.get("status") == "ended":
                return HandlerResult("cancelled", f"{application_type.upper()} Basic sync was stopped.")
            return HandlerResult("failed", str(job.get("message") or "Application status sync failed."))
        except HTTPException as exc:
            return HandlerResult("action_required" if exc.status_code in {401, 409} else "failed", str(exc.detail))

    async def fetch_appeals(self, call, *, client_id: str, target=None, **_kwargs) -> HandlerResult:
        return await self._sync_application_basic(
            call, client_id=client_id, target=target, application_type="appeal",
        )

    async def fetch_drc03s(self, call, *, client_id: str, target=None, **_kwargs) -> HandlerResult:
        return await self._sync_application_basic(
            call, client_id=client_id, target=target, application_type="drc03",
        )

    async def _list_applications(self, call, *, client_id: str, application_type: str) -> HandlerResult:
        from Application.notices.appeal.repository import JsonApplicationRepository
        from Application.sidecar.notice_paths import resolve_notice_root_sync
        from Application.sidecar.temp_cleanup import temp_directory

        repository = JsonApplicationRepository(
            lambda selected_client, kind: resolve_notice_root_sync(selected_client)
            / "appeal" / f"{kind}-state-v1.json",
            temp_directory("notice-locks"),
        )
        page = await asyncio.to_thread(
            repository.list_rows,
            client_id,
            application_type,
            cursor=str(call.arguments.get("cursor", "")),
        )
        return HandlerResult(
            "succeeded",
            f"Read stored {application_type.upper()} records.",
            {"application_type": application_type, **page},
        )

    async def list_appeals(self, call, *, client_id: str, **_kwargs) -> HandlerResult:
        return await self._list_applications(call, client_id=client_id, application_type="appeal")

    async def list_drc03s(self, call, *, client_id: str, **_kwargs) -> HandlerResult:
        return await self._list_applications(call, client_id=client_id, application_type="drc03")

    async def list_refunds(self, call, *, client_id: str, **_kwargs) -> HandlerResult:
        from Application.sidecar.routes.refund_status import _store

        page = await asyncio.to_thread(
            _store().list_rows, client_id, "refund", cursor=str(call.arguments.get("cursor", "")),
        )
        return HandlerResult("succeeded", "Read stored refund-status records.", {"application_type": "refund", **page})

    async def fetch_refunds(self, call, *, client_id: str, target=None, **_kwargs) -> HandlerResult:
        frozen_error = await self._verify_frozen_gst_target(client_id=client_id, target=target)
        if frozen_error is not None:
            return frozen_error
        from Application.sidecar.routes.refund_status import _JOBS, RefundSyncRequest, start_refund_sync

        try:
            started = await start_refund_sync(RefundSyncRequest(client_id=client_id))
            job = _JOBS[str(started["job_id"])]
            await job["task"]
            if job.get("status") == "done":
                return HandlerResult("succeeded", "Refund-status check completed.", {
                    "completed_filing_years": list(job.get("completed_years", ())),
                })
            if job.get("status") == "ended":
                return HandlerResult("cancelled", "Refund-status check was stopped.")
            return HandlerResult("failed", str(job.get("message") or "Refund-status check failed."))
        except HTTPException as exc:
            return HandlerResult("action_required" if exc.status_code in {401, 409} else "failed", str(exc.detail))

    async def list_notices(self, call, *, client_id: str, **_kwargs) -> HandlerResult:
        from Application.tool_runtime.notice_tools import list_notices

        return await list_notices(
            clients=self.clients,
            app_root=self.app_root,
            call=call,
            client_id=client_id,
        )
