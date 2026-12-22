"""Services belong to one sidecar run, independently of gateway enable/disable."""
from __future__ import annotations

import asyncio
from pathlib import Path
from threading import Lock, RLock
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Request

from Application.sidecar.remote_context import DefaultWorkspaceResolver, OperationContext
from Application.sidecar.remote_files import PrivateOutputRegistry
from Application.sidecar.remote_inputs import PrivateInputRegistry
from Application.sidecar.remote_permissions import TransferPermissions
from Application.sidecar.remote_uploads import UploadStore

_INIT_LOCK = Lock()


class RemoteServices:
    def __init__(self, app_root: Path) -> None:
        self.workspace = DefaultWorkspaceResolver(app_root / "app_settings.txt", app_root / "app_settings.json")
        self.permissions = TransferPermissions()
        self.outputs = PrivateOutputRegistry()
        self.inputs = PrivateInputRegistry()
        self.uploads = UploadStore(self.permissions)
        self.import_arguments: dict[str, dict] = {}
        self._commits: set[asyncio.Task] = set()
        self.saved_input_lock = RLock()
        self.saved_inputs = {}
        self.annual_input_lock = asyncio.Lock()
        self.released_annual_inputs = set()
        self.outward_import_lock = RLock()
        self.outward_import_results = {}
        self._maintenance = None
        self._invocations = {}

    async def invoke_once(self, context, request, payload, operation):
        """Retry identity is separate from the per-request audit identifier."""
        from uuid import UUID
        import json
        key = request.headers.get("x-fulminate-invocation")
        if not key:
            return await operation()
        try:
            key = str(UUID(key))
        except ValueError:
            raise HTTPException(422, "Invalid invocation identity.") from None
        identity = context.binding, key
        intent = request.url.path, json.dumps(payload, sort_keys=True)
        existing = self._invocations.get(identity)
        if existing:
            if existing[0] != intent:
                raise HTTPException(409, "This invocation has different business inputs.")
            return await asyncio.shield(existing[1])
        task = asyncio.create_task(operation())
        self._invocations[identity] = intent, task
        return await asyncio.shield(task)

    async def _expire_uploads(self):
        while True:
            await asyncio.sleep(60)
            await asyncio.to_thread(self.uploads.expire)

    async def execute(self, *arguments) -> dict:
        return await self.run_file_operation(self.uploads.execute, *arguments)

    async def run_file_operation(self, operation, *arguments, **kwargs):
        # Accepted file work outlives a lost connection. Shutdown waits before
        # cleaning inputs, including readers and output publication.
        task = asyncio.create_task(asyncio.to_thread(operation, *arguments, **kwargs))
        self._commits.add(task)
        task.add_done_callback(self._commits.discard)
        return await asyncio.shield(task)

    async def aclose(self) -> None:
        if self._maintenance is not None:
            self._maintenance.cancel()
            await asyncio.gather(self._maintenance, return_exceptions=True)
        await self.drain_invocations()
        portal = getattr(self, "portal_operations", None)
        if portal is not None:
            await portal.aclose()
        if self._commits:
            await asyncio.gather(*tuple(self._commits), return_exceptions=True)
        processing = getattr(self, "processing_state", None)
        if processing is not None:
            await processing.aclose()
        self.close()

    async def drain_invocations(self):
        if self._invocations:
            await asyncio.gather(*(record[1] for record in tuple(self._invocations.values())), return_exceptions=True)

    def close(self) -> None:
        cleanup_failed = False
        for service in (self.uploads, self.inputs, self.outputs):
            try:
                service.close()
            except OSError:
                cleanup_failed = True
        self.import_arguments.clear()
        self.saved_inputs.clear()
        self.released_annual_inputs.clear()
        self.outward_import_results.clear()
        if cleanup_failed:
            raise RuntimeError("Some private transfer files could not be cleaned.")

    def context(self, request: Request, client_id: str | None = None, *,
                operation_group: Literal["portal", "processing"] = "processing") -> OperationContext:
        identity = request.state.caller_identity
        if identity.caller_type not in {"remote_browser", "browser_dev", "full_development"}:
            raise HTTPException(403, "This adapter requires private browser access.")
        from Application.security.authentication.routes import request_user
        from Application.security.authorization.service import require_client_access
        user = request_user(request)
        if client_id is not None:
            require_client_access(user, client_id)
        return OperationContext(uuid4().hex, "user:" + user.user_id, self.workspace.resolve(), client_id,
                                source="ui", operation_group=operation_group, is_admin=user.role == "admin")


def remote_services(request: Request) -> RemoteServices:
    with _INIT_LOCK:
        services = getattr(request.app.state, "remote_services", None)
        if services is None:
            registry = request.app.state.module_registry
            from Application.sidecar.config import resolve_app_root
            services = RemoteServices(Path(getattr(registry, "app_root", resolve_app_root())))
            request.app.state.remote_services = services
        if services._maintenance is None:
            try:
                services._maintenance = asyncio.get_running_loop().create_task(services._expire_uploads())
            except RuntimeError:
                pass
        return services
