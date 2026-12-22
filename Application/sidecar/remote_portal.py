"""Owned portal jobs and opaque live-session references for private adapters."""
from __future__ import annotations

from dataclasses import dataclass
import asyncio
from uuid import uuid4

from Application.sidecar.remote_context import OperationContext
from Application.sidecar.remote_permissions import TransferError
PORTAL_SHUTDOWN_SECONDS = 10


@dataclass(frozen=True)
class OwnedOperation:
    binding: tuple[str, str, str | None]
    kind: str
    resource_id: str


class PortalOperations:
    def __init__(self) -> None:
        self.records: dict[str, OwnedOperation] = {}
        self.outputs: dict[str, list[dict]] = {}
        self.portals: dict[str, str] = {}
        self.tasks: set[asyncio.Task] = set()

    def track(self, task: asyncio.Task) -> None:
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def aclose(self) -> None:
        if self.tasks:
            for task in tuple(self.tasks):
                task.cancel()
            done, pending = await asyncio.wait(tuple(self.tasks), timeout=PORTAL_SHUTDOWN_SECONDS)
            for task in done:
                if not task.cancelled():
                    task.exception()
            if pending:
                raise RuntimeError("Portal shutdown is still releasing resources; private inputs were preserved.")
        self.close()

    def bind(self, context: OperationContext, kind: str, resource_id: str) -> str:
        key = uuid4().hex
        self.records[key] = OwnedOperation(context.binding, kind, resource_id)
        return key

    def resolve(self, context: OperationContext, key: str, kind: str) -> str:
        item = self.records.get(key)
        if item is None or not context.owns(item.binding) or item.kind != kind:
            raise TransferError("The selected portal operation is unavailable.")
        return item.resource_id

    def close(self) -> None:
        self.records.clear()
        self.outputs.clear()
        self.portals.clear()


def portal_operations(services) -> PortalOperations:
    if not hasattr(services, "portal_operations"):
        services.portal_operations = PortalOperations()
    return services.portal_operations


def login_projection(context: OperationContext, services, key: str, manager) -> dict:
    state = portal_operations(services)
    job_id = state.resolve(context, key, "login")
    job = manager.get(job_id)
    if job.get("client_id") != context.client_id:
        raise TransferError("The selected login operation is unavailable.")
    value = str(job.get("state") or "queued")
    result = {"job_id": key, "client_id": context.client_id, "state": value,
              "progress_code": job.get("progress_code", ""),
              "runtime_attention": value == "needs_user_action",
              "progress_message": "Complete the GST login on the runtime machine, then continue."
              if value == "needs_user_action" else "GST login " + value.replace("_", " ") + "."}
    if value == "completed":
        # This private engine map is read only after authorizing its owning job.
        # It never crosses the transport boundary or changes the login manager.
        session_id = manager._engine_sessions.get(job_id, "")
        from Application.sidecar.session_store import get_session_target
        target = get_session_target(session_id)
        if target is None or target[0] != context.client_id or target[1] != job.get("login_id"):
            raise TransferError("The completed portal session is unavailable. Start login again.")
        if key not in state.portals:
            from dataclasses import replace
            owner = replace(context, principal_id=state.records[key].binding[0], is_admin=False)
            state.portals[key] = state.bind(owner, "session", session_id)
        result["portal_id"] = state.portals[key]
    return result


def resolve_portal(context: OperationContext, services, portal_id: str) -> str:
    session_id = portal_operations(services).resolve(context, portal_id, "session")
    from Application.sidecar.session_store import get_session_target
    target = get_session_target(session_id)
    if target is None or target[0] != context.client_id or target[2] != "GST":
        raise TransferError("The selected GST session is unavailable. Start login again.")
    return session_id


def require_module(request, module_id: str) -> None:
    registry = getattr(request.app.state, "module_registry", None)
    try:
        available = bool(registry and registry.has_module(module_id))
    except Exception:
        available = False
    if not available:
        raise TransferError("This GST module is unavailable on the runtime machine.")
