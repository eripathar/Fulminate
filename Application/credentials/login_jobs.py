from __future__ import annotations

import asyncio
import contextlib
import re
import uuid
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from Application.credentials.database import ActivityHistory, Client, ClientLogin, LoginJob, utc_now
from Application.credentials.service import CredentialLease, CredentialService, get_credential_service
from Application.resource_coordination import ResourceKey, local_resource_coordinator

NONTERMINAL_STATES = ("queued", "running", "retrying", "needs_user_action")
TERMINAL_STATES = ("completed", "failed", "cancelled")
ALLOWED_REASONS = {
    "AUTHENTICATED",
    "PASSWORD_INCORRECT",
    "PASSWORD_EXPIRED",
    "CAPTCHA_REQUIRED",
    "OTP_REQUIRED",
    "CONFIRMATION_REQUIRED",
    "USER_ACTION_REQUIRED",
    "BROWSER_CLOSED",
    "AUTOMATION_ERROR",
    "CREDENTIAL_ERROR",
    "CANCELLED_BY_CALLER",
    "PROCESS_INTERRUPTED",
    "PORTAL_DOWNTIME",
    "AUTOMATION_REJECTED",
    "BROWSER_SESSION_LOST",
    "LOGIN_TIMEOUT",
    "UNKNOWN_LOGIN_FAILURE",
}


def gst_login_cause(state: object, message: object = "") -> tuple[str, str]:
    """Map portal state to a concise display message without exposing raw errors."""
    current = str(state or "").lower()
    text = str(message or "").upper()
    if current == "wrong_password":
        return "PASSWORD_INCORRECT", "What happened: The password was not accepted."
    if current == "manual_required":
        if "EXPIRED" in text:
            return "PASSWORD_EXPIRED", "What happened: The GST portal reports that the password has expired."
        return "CAPTCHA_REQUIRED", "What happened: CAPTCHA or manual sign-in is required."
    if current == "automation_rejected":
        return "AUTOMATION_REJECTED", "What happened: The GST portal rejected automated sign-in."
    if current in {"cdp_import_failed", "browser_closed"} or "BROWSER" in text and ("CLOSED" in text or "SESSION" in text):
        return "BROWSER_SESSION_LOST", "What happened: The browser session was no longer available."
    if "DOWNTIME" in text or "MAINTENANCE" in text:
        retry_match = re.search(
            r"\bTry(?: again)? after (?P<retry>\d{1,2}:\d{2}\s*(?:AM|PM)(?:\s+on\s+\d{1,2}\s+[A-Za-z]{3}\s+\d{4})?)",
            str(message or ""),
            flags=re.IGNORECASE,
        )
        retry_text = f" Try again after {retry_match.group('retry')}." if retry_match else " Please try again after the maintenance window."
        return "PORTAL_DOWNTIME", f"What happened: The GST portal is under scheduled downtime.{retry_text}"
    if "TIMEOUT" in text or "TIMED OUT" in text:
        return "LOGIN_TIMEOUT", "What happened: Sign-in could not be confirmed before it timed out."
    return "UNKNOWN_LOGIN_FAILURE", "What happened: Could not confirm sign-in."


class LoginJobManager:
    def __init__(self, credentials: CredentialService | None = None) -> None:
        self._credentials = credentials
        self._tasks: dict[str, asyncio.Task] = {}
        self._engine_sessions: dict[str, str] = {}

    @property
    def credentials(self) -> CredentialService:
        return self._credentials or get_credential_service()

    @staticmethod
    def _public(job: LoginJob) -> dict:
        return {
            "job_id": job.job_id,
            "client_id": job.client_id,
            "login_id": job.login_id,
            "state": job.state,
            "caller_type": job.caller_type,
            "initiator_type": job.initiator_type,
            "actor_label": job.actor_label,
            "progress_code": job.progress_code,
            "progress_message": job.progress_message,
            "completion_reason": job.completion_reason,
            "created_at": job.created_at.isoformat(),
            "updated_at": job.updated_at.isoformat(),
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        }

    def get(self, job_id: str) -> dict:
        with self.credentials.database.session_factory() as session:
            job = session.get(LoginJob, job_id)
            if job is None:
                raise KeyError(job_id)
            return self._public(job)

    def list_recent(self, limit: int = 100) -> list[dict]:
        with self.credentials.database.session_factory() as session:
            rows = session.execute(
                select(LoginJob, Client.name, ClientLogin.portal_type)
                .join(Client, Client.client_id == LoginJob.client_id)
                .join(ClientLogin, ClientLogin.login_id == LoginJob.login_id)
                .order_by(LoginJob.created_at.desc())
                .limit(max(1, min(int(limit), 500)))
            ).all()
            return [
                {
                    **self._public(job),
                    "portal_type": str(portal_type),
                    "safe_client_label": str(client_name or "Saved client"),
                }
                for job, client_name, portal_type in rows
            ]

    def create(self, login_id: str, *, caller_type: str, initiator_type: str, actor_reference: str = "", actor_label: str = "") -> dict:
        with self.credentials.database.session_factory.begin() as session:
            login = session.get(ClientLogin, login_id)
            if login is None or login.status != "active":
                raise KeyError(login_id)
            active = session.scalar(select(LoginJob).where(LoginJob.login_id == login_id, LoginJob.state.in_(NONTERMINAL_STATES)))
            if active is not None:
                return self._public(active)
            job = LoginJob(
                job_id=f"job_{uuid.uuid4().hex}",
                client_id=login.client_id,
                login_id=login_id,
                state="queued",
                caller_type=caller_type,
                initiator_type=initiator_type,
                actor_label=str(actor_label or "")[:48],
                progress_code="QUEUED",
                progress_message="Login queued.",
            )
            session.add(job)
            try:
                session.flush()
            except IntegrityError:
                session.rollback()
                with self.credentials.database.session_factory() as lookup:
                    existing = lookup.scalar(
                        select(LoginJob).where(LoginJob.login_id == login_id, LoginJob.state.in_(NONTERMINAL_STATES))
                    )
                    if existing is None:
                        raise
                    return self._public(existing)
            response = self._public(job)
        task = asyncio.create_task(self._run(job.job_id, actor_reference))
        self._tasks[job.job_id] = task
        task.add_done_callback(lambda _task, job_id=job.job_id: self._tasks.pop(job_id, None))
        return response

    def _set_state(
        self,
        job_id: str,
        state: str,
        *,
        code: str,
        message: str,
        reason: str = "",
        actor_reference: str = "",
    ) -> None:
        if reason and reason not in ALLOWED_REASONS:
            reason = "AUTOMATION_ERROR"
        with self.credentials.database.session_factory.begin() as session:
            job = session.get(LoginJob, job_id)
            if job is None or job.state in TERMINAL_STATES:
                return
            job.state = state
            job.progress_code = code
            job.progress_message = message[:255]
            job.completion_reason = reason
            job.updated_at = utc_now()
            if state in TERMINAL_STATES:
                job.completed_at = utc_now()
                if state == "completed":
                    login = session.get(ClientLogin, job.login_id)
                    if login is not None:
                        login.last_successful_login_at = utc_now()
                        login.updated_at = utc_now()
                session.add(
                    ActivityHistory(
                        result="success" if state == "completed" else "failure",
                        job_id=job.job_id,
                        client_id=job.client_id,
                        login_id=job.login_id,
                        caller_type=job.caller_type,
                        initiator_type=job.initiator_type,
                        completion_reason=reason,
                        actor_reference=str(actor_reference or "")[:128],
                    )
                )

    async def _run(self, job_id: str, actor_reference: str) -> None:
        self._set_state(job_id, "running", code="STARTING", message="Starting portal login.")
        try:
            job = self.get(job_id)
            lease = await asyncio.to_thread(self.credentials.acquire_lease, job["login_id"])
            await self._run_for_lease(job_id, lease, actor_reference)
        except asyncio.CancelledError:
            self._set_state(
                job_id,
                "cancelled",
                code="CANCELLED",
                message="Login cancelled.",
                reason="CANCELLED_BY_CALLER",
                actor_reference=actor_reference,
            )
            raise
        except Exception:
            self._set_state(
                job_id,
                "failed",
                code="LOGIN_FAILED",
                message="Portal login could not be completed.",
                reason="AUTOMATION_ERROR",
                actor_reference=actor_reference,
            )
        finally:
            self._scrub_gst_password(job_id)

    async def _run_for_lease(
        self, job_id: str, lease: CredentialLease, actor_reference: str
    ) -> None:
        resource = await local_resource_coordinator.acquire(
            ResourceKey.portal(lease.login_id, lease.portal_type)
        )
        async with resource:
            if lease.portal_type == "GST":
                await self._run_gst(job_id, lease, actor_reference)
            elif lease.portal_type == "IT":
                await self._run_income_tax(job_id, lease, actor_reference)
            else:
                self._set_state(
                    job_id, "failed", code="IDENTITY_CHECK_UNAVAILABLE",
                    message="TDS portal identity verification is not implemented.",
                    reason="IDENTITY_CHECK_UNAVAILABLE", actor_reference=actor_reference,
                )

    def _scrub_gst_password(self, job_id: str) -> None:
        engine_id = self._engine_sessions.get(job_id, "")
        if not engine_id:
            return
        from Application.sidecar.session_store import get_session

        downloader = get_session(engine_id)
        if downloader is not None:
            downloader.password = ""

    async def _run_gst(self, job_id: str, lease: CredentialLease, actor_reference: str) -> None:
        from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
        from Application.sidecar.routes.session_workflow_state import finalize_created_session, start_portal_login_task
        from Application.sidecar.session_store import acquire_or_create_session_for_client

        client = await asyncio.to_thread(self.credentials.get_client, lease.client_id)
        login = next(item for item in client["logins"] if item["login_id"] == lease.login_id)
        download_dir = str(resolve_default_download_dir(resolve_app_root()))
        client_view = SimpleNamespace(
            gstin=login["identifier_value"], name=client["name"], username=lease.username
        )

        async def finalize(session_id: str) -> None:
            await finalize_created_session(session_id, download_dir=download_dir, client=client_view)

        acquired = await acquire_or_create_session_for_client(
            username=lease.username,
            password=lease.password,
            download_dir=download_dir,
            gstin=login["identifier_value"],
            trade_name=client["name"],
            client_id=lease.client_id,
            login_id=lease.login_id,
            portal_type=lease.portal_type,
            on_created=finalize,
        )
        self._engine_sessions[job_id] = acquired.session_id
        downloader = acquired.downloader
        downloader.username = lease.username
        downloader.password = lease.password
        start_portal_login_task(downloader)
        while True:
            state = str(getattr(downloader, "_portal_login_state", "auto_login") or "auto_login")
            message = str(getattr(downloader, "_portal_login_message", "") or "")
            if state == "logged_in":
                from Application.browser_core.gst_session_identity import verify_active_gst_identity

                await verify_active_gst_identity(downloader, login["identifier_value"])
                downloader.password = ""
                self._set_state(job_id, "completed", code="AUTHENTICATED", message="Portal login successful.", reason="AUTHENTICATED", actor_reference=actor_reference)
                return
            if state in {"wrong_password", "manual_required"}:
                downloader.password = ""
                reason, safe_message = gst_login_cause(state, message)
                self._set_state(job_id, "needs_user_action", code=reason, message=safe_message, reason=reason)
                return
            if state in {"automation_rejected", "cdp_import_failed", "browser_closed", "error"}:
                downloader.password = ""
                reason, safe_message = gst_login_cause(state, message)
                self._set_state(job_id, "failed", code=reason, message=safe_message, reason=reason, actor_reference=actor_reference)
                return
            await asyncio.sleep(0.2)

    async def _run_income_tax(self, job_id: str, lease: CredentialLease, actor_reference: str) -> None:
        from Incometax.credentials import IncomeTaxCredentials
        from Incometax.session import income_tax_login_manager

        engine_id, state, _message = await income_tax_login_manager.start(
            IncomeTaxCredentials(login=lease.username, password=lease.password), "pw", False
        )
        self._engine_sessions[job_id] = engine_id
        if state == "logged_in":
            self._set_state(job_id, "completed", code="AUTHENTICATED", message="Portal login successful.", reason="AUTHENTICATED", actor_reference=actor_reference)
        elif state in {"confirmation_required", "manual_action_required", "wrong_password"}:
            reason = {
                "confirmation_required": "CONFIRMATION_REQUIRED",
                "manual_action_required": "OTP_REQUIRED",
                "wrong_password": "PASSWORD_INCORRECT",
            }[state]
            self._set_state(job_id, "needs_user_action", code=reason, message="Login needs user action.", reason=reason)
        else:
            self._set_state(job_id, "failed", code="AUTOMATION_ERROR", message="Portal login failed.", reason="AUTOMATION_ERROR", actor_reference=actor_reference)

    async def continue_job(self, job_id: str, *, actor_reference: str = "") -> dict:
        job = self.get(job_id)
        if job["state"] != "needs_user_action":
            raise ValueError("Login job is not waiting for user action.")
        lease = await asyncio.to_thread(self.credentials.acquire_lease, job["login_id"])
        engine_id = self._engine_sessions.get(job_id, "")
        self._set_state(job_id, "retrying", code="CONTINUING", message="Continuing portal login.")
        if lease.portal_type == "GST":
            from Application.sidecar.routes.session_workflow_state import get_manual_continue_event
            from Application.sidecar.session_store import get_session

            downloader = get_session(engine_id)
            if downloader is None:
                raise RuntimeError("Portal browser is no longer available.")
            get_manual_continue_event(downloader).set()
            self._tasks[job_id] = asyncio.create_task(self._run_for_lease(job_id, lease, actor_reference))
        else:
            from Incometax.session import income_tax_login_manager

            resource = await local_resource_coordinator.acquire(
                ResourceKey.portal(lease.login_id, lease.portal_type)
            )
            async with resource:
                state, _message = await income_tax_login_manager.continue_dual_login(engine_id)
            if state == "logged_in":
                self._set_state(job_id, "completed", code="AUTHENTICATED", message="Portal login successful.", reason="AUTHENTICATED", actor_reference=actor_reference)
            else:
                self._set_state(job_id, "needs_user_action", code="USER_ACTION_REQUIRED", message="Login still needs user action.", reason="USER_ACTION_REQUIRED")
        return self.get(job_id)

    async def retry(self, job_id: str, *, actor_reference: str = "") -> dict:
        job = self.get(job_id)
        if job["state"] != "needs_user_action":
            raise ValueError("Login job is not waiting for a retry.")
        self._set_state(job_id, "retrying", code="RETRYING", message="Retrying with the latest saved credential.")
        self._tasks[job_id] = asyncio.create_task(self._run(job_id, actor_reference))
        return self.get(job_id)

    async def cancel(self, job_id: str, *, actor_reference: str = "") -> dict:
        task = self._tasks.pop(job_id, None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        engine_id = self._engine_sessions.pop(job_id, "")
        login_id = self.get(job_id)["login_id"]
        metadata = await asyncio.to_thread(self.credentials.get_login, login_id)
        if engine_id and metadata["portal_type"] == "GST":
            from Application.sidecar.session_store import destroy_session

            await destroy_session(engine_id)
        elif engine_id:
            from Incometax.session import income_tax_login_manager

            await income_tax_login_manager.cancel(engine_id)
        self._set_state(job_id, "cancelled", code="CANCELLED", message="Login cancelled.", reason="CANCELLED_BY_CALLER", actor_reference=actor_reference)
        return self.get(job_id)


login_job_manager = LoginJobManager()
