from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable

from Application.business_rules.gstin_validation import normalize_gstin
from Application.credentials.service import get_credential_service
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.core import RecoRequest
from Application.sidecar.reco_jobs import RecoJobManager, TERMINAL_RETENTION_SECONDS
from Application.security.authorization.service import require_client_access


class RecoClientIdentityError(ValueError):
    pass


class PerClientRecoCoordinator:
    """Replaceable local boundary that gives each saved client one worker lane."""

    def __init__(
        self,
        runtime_root: Path | None = None,
        *,
        manager_factory: Callable[..., RecoJobManager] = RecoJobManager,
    ) -> None:
        self._runtime_root = runtime_root
        self._manager_factory = manager_factory
        self._base = manager_factory(runtime_root)
        self.store = self._base.store
        self.jobs = self._base.jobs
        self._managers: dict[tuple[str, str], RecoJobManager] = {}
        self._guard = asyncio.Lock()
        self._workspace_controls: dict[tuple[str, str], asyncio.Lock] = {}

    async def startup(self) -> None:
        if self._runtime_root is None:
            from Application.sidecar.config import resolve_default_download_dir
            from Application.sidecar.temp_cleanup import temp_directory
            self.store.root = temp_directory("reco-jobs").resolve()
            self.store.download_root = resolve_default_download_dir().resolve()
        await self._base.startup()

    async def shutdown(self) -> None:
        await self._base.shutdown()

    async def start(
        self,
        request: RecoRequest,
        *,
        job_mode: str,
        installed_modules: dict[str, bool],
        workspace_user=None,
        previous_id: str = "",
        remote_owner: str | None = None,
    ):
        client_id, safe_label = await self._resolve_client_identity(request.gstin_folder)
        if workspace_user is not None:
            require_client_access(workspace_user, client_id)
        key = (client_id, "GST")
        async with self._guard:
            manager = self._managers.get(key)
            if manager is None:
                manager = self._manager_factory(self._runtime_root)
                manager.store = self.store
                manager.jobs = self.jobs
                self._managers[key] = manager
            control = self._workspace_controls.setdefault(key, asyncio.Lock())
        async with control:
            if workspace_user is not None:
                active = self.workspace_job(client_id, request.reco_kind)
                if active and active[1]["workspace_owner"] != workspace_user.user_id:
                    raise RuntimeError("A reconciliation is already running.")
                if active and active[0] != previous_id:
                    return manager.build_response(active[0])
                if previous_id and (not active or not self.can_continue(active[1])):
                    raise RecoClientIdentityError("This reconciliation review is no longer waiting for input.")
            metadata = {"client_id": client_id, "portal_type": "GST", "safe_client_label": safe_label}
            workspace = {}
            if remote_owner is not None:
                metadata.update(owner=remote_owner, remote_job=True, _activity_identity_resolved=True)
                workspace["workspace_metadata"] = metadata
            if workspace_user is not None:
                metadata.update(workspace_owner=workspace_user.user_id, workspace_request=request,
                                workspace_mode=job_mode, _activity_identity_resolved=True)
                if previous_id and active:
                    metadata["workspace_activity_id"] = active[1].get("workspace_activity_id") or previous_id
                workspace = {"workspace_metadata": metadata, "workspace_stop": self.stop}
            response = await manager.start(request, job_mode=job_mode, installed_modules=installed_modules, **workspace)
            job = self.jobs.get(response.job_id)
            if job is not None:
                job.update(metadata)
                if workspace_user is not None and previous_id and active:
                    active[1]["workspace_continued"] = response.job_id
            return response

    def workspace_job(self, client_id: str, kind: str, owner: str | None = None):
        return next(((job_id, job) for job_id, job in reversed(self.jobs.items())
                     if job.get("client_id") == client_id and job.get("reco_kind") == kind
                     and job.get("workspace_owner") and (owner is None or job["workspace_owner"] == owner)
                     and not job.get("workspace_continued")
                     and (job.get("status") in {"running", "stopping"} or (self.can_continue(job) and not self.review_expired(job)))), None)

    @staticmethod
    def review_expired(job: dict) -> bool:
        completed = job.get("completed_at_epoch")
        return bool(completed and time.time() - float(completed) >= TERMINAL_RETENTION_SECONDS)

    @staticmethod
    def can_continue(job: dict) -> bool:
        return job.get("status") == "awaiting_input" or (
            job.get("workspace_mode") == "prepare" and job.get("status") == "done"
        )

    async def stop(self, job_id: str):
        job = self.jobs.get(job_id)
        if job and job.get("workspace_owner"):
            control = self._workspace_controls[(job["client_id"], "GST")]
            async with control:
                while job.get("workspace_continued"):
                    job_id = job["workspace_continued"]
                    job = self.jobs.get(job_id, {})
                return await self._base.stop(job_id)
        return await self._base.stop(job_id)

    async def response(self, job_id: str):
        return await self._base.response(job_id)

    def build_response(self, job_id: str):
        return self._base.build_response(job_id)

    async def _resolve_client_identity(self, gstin_folder: str) -> tuple[str, str]:
        expected = normalize_gstin(extract_gstin_from_folder(str(gstin_folder or "")))
        if not expected:
            raise RecoClientIdentityError("The reconciliation folder does not contain a valid GST client identity.")
        clients = await asyncio.to_thread(get_credential_service().list_clients, portal_type="GST")
        matches: list[dict[str, Any]] = []
        for client in clients:
            if any(
                login.get("portal_type") == "GST"
                and login.get("status") == "active"
                and normalize_gstin(login.get("identifier_value")) == expected
                for login in client.get("logins", ())
            ):
                matches.append(client)
        if len(matches) != 1:
            raise RecoClientIdentityError(
                "Reconciliation requires one saved active GST client matching the selected folder."
            )
        return str(matches[0]["client_id"]), str(matches[0].get("name") or "Saved client")


reco_job_manager = PerClientRecoCoordinator()
