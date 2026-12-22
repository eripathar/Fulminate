"""Human access to Tasks and schedules; machine principal checks stay separate."""
from __future__ import annotations

import asyncio

from fastapi import HTTPException, Request

from Application.security.authentication.routes import admin_user, request_user
from Application.tool_runtime.contracts import TaskRecord
from Application.tool_runtime.principal_access import PrincipalAccess, access_for_user, human_principal
from Application.security.authorization.service import effective_client_ids

TASK_NOT_FOUND = "Task was not found."


def require_human_task_access(request: Request, record: TaskRecord) -> None:
    user = request_user(request)
    if record.source == "mcp":
        admin_user(user)
        return
    # L4: the starter or an Admin (stepping in is logged), including untargeted Tasks.
    from Application.sidecar.client_access import require_owned
    from Application.tool_runtime.principal_access import principal_user_id

    owner = principal_user_id(str(getattr(record, "principal_id", "") or ""))
    require_owned(user, {"owner": owner}, not_found=TASK_NOT_FOUND)


def human_task_visible(request: Request, record: TaskRecord) -> bool:
    try:
        require_human_task_access(request, record)
    except HTTPException as exc:
        if exc.status_code not in {401, 403, 404}:
            raise
        return False
    return True


async def require_task_access(request: Request, task_id: str) -> TaskRecord:
    user = await asyncio.to_thread(request_user, request)
    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Task access is unavailable.")
    record = await runtime.store.get_task(task_id)
    if record is None:
        raise HTTPException(status_code=404, detail=TASK_NOT_FOUND)
    await asyncio.to_thread(require_human_task_access, request, record)
    targets = await runtime.store.list_task_targets(task_id)
    if targets:
        allowed = await asyncio.to_thread(effective_client_ids, user)
        if any(not target.get("client_id") or target["client_id"] not in allowed for target in targets):
            raise HTTPException(status_code=403, detail="You do not have access to this task.")
    return record


async def task_visible(request: Request, task_id: str) -> bool:
    try:
        await require_task_access(request, task_id)
    except HTTPException as exc:
        if exc.status_code not in {401, 403, 404, 503}:
            raise
        return False
    return True


# Parts of a public Task that can carry client entries saved when the Task ran.
_RESULT_PARTS = ("result", "safe_summary", "target_results", "error")


async def _hidden_entry(item, access: PrincipalAccess, clients) -> bool:
    if not isinstance(item, dict):
        return False
    if item.get("client_id") and str(item["client_id"]) not in access.client_ids:
        return True
    if item.get("schedule_id") and isinstance(item.get("target"), dict):
        # The same check as the Automations page (L4 + L11); hidden when it cannot be checked.
        from Application.tool_runtime.schedule_access import schedule_visible
        return clients is None or not await schedule_visible(access, item, clients)
    return False


async def _without_hidden(value, access: PrincipalAccess, clients):
    if isinstance(value, dict):
        return {key: None if await _hidden_entry(item, access, clients) else await _without_hidden(item, access, clients)
                for key, item in value.items()}
    if isinstance(value, list):
        return [await _without_hidden(item, access, clients) for item in value
                if not await _hidden_entry(item, access, clients)]
    return value


async def task_reader(request: Request) -> PrincipalAccess:
    """The signed-in person's current role and client grants."""
    return await asyncio.to_thread(_session_access, request)


async def current_task_view(task: dict, access: PrincipalAccess | None, clients) -> dict:
    """L3: grants are live, so clients and schedules stored in a Task result (for example an
    earlier client or schedule list) are filtered again on every read."""
    if access is None or access.is_admin:
        return task
    return {key: await _without_hidden(value, access, clients) if key in _RESULT_PARTS else value
            for key, value in task.items()}


def _session_access(request: Request) -> PrincipalAccess:
    user = request_user(request)
    is_admin = str(getattr(user, "role", "") or "").strip().casefold() == "admin"
    return access_for_user(user, frozenset() if is_admin else effective_client_ids(user))


async def schedule_viewer(request: Request) -> PrincipalAccess | None:
    """The signed-in person's schedule access, or None without a session."""
    try:
        return await asyncio.to_thread(_session_access, request)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        return None


async def require_schedule_access(request: Request, schedule_id: str) -> None:
    """E7: L4 + L11. Someone else's schedule is 404; a client not granted is 403."""
    from Application.tool_runtime.schedule_access import schedule_client_ids

    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Schedule access is unavailable.")
    access = await asyncio.to_thread(_session_access, request)
    schedule = await runtime.schedules.store.get(schedule_id)
    if schedule is None or not access.owns(human_principal(schedule.owner_id)):
        raise HTTPException(status_code=404, detail="The requested schedule was not found.")
    if not access.is_admin:
        client_ids = await schedule_client_ids(runtime.clients, schedule.target)
        if client_ids is None or not access.allows(client_ids):
            raise HTTPException(status_code=403, detail="You do not have access to every client in this schedule.")
