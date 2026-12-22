"""Who may see and control a schedule (L4 owner or Admin, L11 every client granted)."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from Application.tool_runtime.client_directory import ClientResolutionError
from Application.tool_runtime.principal_access import (
    PrincipalAccess, human_principal, log_admin_step_in,
)
from Application.tool_runtime.schemas import ClientTarget

SCHEDULE_NOT_FOUND = "Schedule was not found."
SCHEDULE_CLIENTS_DENIED = "You do not have access to every client in this schedule."
OWNER_REQUIRED_MESSAGE = "This schedule needs an Admin to re-save it before it can run."
OWNER_ACCESS_MESSAGE = (
    "Run skipped because the schedule owner no longer has an active account "
    "with access to every client in this schedule."
)


async def schedule_client_ids(clients, target: Mapping[str, Any]) -> tuple[str, ...] | None:
    """Current clients behind a stored target; None when a direct reference cannot be resolved."""
    try:
        value = ClientTarget.model_validate(dict(target))
        if value.kind == "selection":
            ids = list(value.client_ids)
            for segment_id in value.segment_ids:
                try:
                    ids.extend(item.client_id for item in await clients.segment_members_by_id(segment_id))
                except ClientResolutionError:
                    continue  # A removed segment holds no clients.
            return tuple(dict.fromkeys(ids))
        if value.kind == "segment":
            try:
                return tuple(item.client_id for item in await clients.segment_members(value.value))
            except ClientResolutionError:
                return ()
        return await clients.resolve_members(value)
    except (ClientResolutionError, ValueError):
        return None


async def schedule_visible(access: PrincipalAccess, schedule, clients) -> bool:
    owner_id = _owner_id(schedule)
    if not access.owns(human_principal(owner_id)):
        return False
    if access.is_admin:
        return True
    client_ids = await schedule_client_ids(clients, _target(schedule))
    return client_ids is not None and access.allows(client_ids)


async def require_schedule_control(access: PrincipalAccess, schedule, clients) -> None:
    """Raise the not-found message for someone else's schedule, then check every client."""
    if schedule is None or not access.owns(human_principal(_owner_id(schedule))):
        raise ValueError(SCHEDULE_NOT_FOUND)
    if not access.is_admin:
        client_ids = await schedule_client_ids(clients, _target(schedule))
        if client_ids is None or not access.allows(client_ids):
            raise ValueError(SCHEDULE_CLIENTS_DENIED)
    log_admin_step_in(access, human_principal(_owner_id(schedule)))


async def require_run_clients(access: PrincipalAccess, task_store, task_id: str) -> None:
    """A retry or stop acts on a recorded run, whose clients can differ from the
    schedule's current ones after an edit: every client of that run must be granted."""
    if not task_id or access.is_admin:
        return
    targets = await task_store.list_task_targets(task_id)
    if not access.allows(str(item.get("client_id") or "") for item in targets):
        raise ValueError(SCHEDULE_CLIENTS_DENIED)


def _owner_id(schedule) -> str:
    if isinstance(schedule, Mapping):
        return str(schedule.get("owner_id") or "")
    return str(getattr(schedule, "owner_id", "") or "")


def _target(schedule) -> Mapping[str, Any]:
    return schedule.get("target", {}) if isinstance(schedule, Mapping) else schedule.target
