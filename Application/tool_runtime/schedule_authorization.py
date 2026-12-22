"""Canonical standing consent, shared by schedule gates and atomic queue claims."""
from __future__ import annotations

import hashlib
import hmac
import sqlite3
from sqlalchemy.exc import DBAPIError
from datetime import datetime, timezone

from Application.tool_runtime.approval_policy import safety_fingerprint
from Application.tool_runtime.contracts import canonical_json
from Application.tool_runtime.schemas import ClientTarget


def execution_window_current(value: str) -> bool:
    try:
        return datetime.fromisoformat(value) > datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return False


def child_tool_name(key: str) -> str:
    return key if key in {"fetch_notices", "fetch_appeals", "fetch_drc03s"} else "fetch_returns"


def schedule_tool_safety(registry, definition, arguments):
    if definition is None or "schedule" not in definition.allowed_sources or not definition.is_advertised:
        raise ValueError("A scheduled tool is unavailable.")
    if definition.ref.name != "task_scheduled_tasks":
        return safety_fingerprint(definition)
    children = []
    for item in arguments.get("tasks", ()):
        child = registry.resolve(child_tool_name(str(item.get("key", ""))))
        if child is None or "schedule" not in child.allowed_sources or not child.is_advertised:
            raise ValueError("A scheduled child tool is unavailable.")
        children.append((str(item.get("key", "")), safety_fingerprint(child)))
    return {"wrapper": safety_fingerprint(definition), "tasks": tuple(children)}


def standing_fingerprint(schedule, registry, member_ids: tuple[str, ...], dynamic: bool) -> str:
    name, version = schedule.tool_ref.rsplit("@", 1)
    value = {
        "tool_ref": schedule.tool_ref, "target": schedule.target,
        "period": schedule.period, "arguments": schedule.arguments,
        "cron": schedule.cron, "trigger_kind": schedule.trigger_kind,
        "run_at": schedule.run_at, "timezone": schedule.timezone,
        "misfire_policy": schedule.misfire_policy,
        "member_ids": member_ids, "dynamic": dynamic,
        "tool_safety": schedule_tool_safety(registry, registry.resolve(name, int(version)), schedule.arguments),
    }
    return "standing:v1:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def grant_is_current(conn: sqlite3.Connection, schedule_id: str, revision: int, registry, clients, *, propagate_transient: bool = False) -> bool:
    # Called on the runtime database owner thread; claim_next already owns its
    # transaction. Directory lookup uses the same exact resolver as authorization.
    from Application.tool_runtime.schedule_store import _to_record

    row = conn.execute("SELECT * FROM schedules WHERE schedule_id=? AND revision=?", (schedule_id, revision)).fetchone()
    grant = conn.execute(
        "SELECT * FROM schedule_grants WHERE schedule_id=? AND revision=? AND revoked_at='' ORDER BY created_at DESC LIMIT 1",
        (schedule_id, revision),
    ).fetchone()
    if row is None or grant is None or registry is None or clients is None:
        return False
    try:
        schedule = _to_record(row)
        target = ClientTarget.model_validate(schedule.target)
        dynamic = bool(grant["dynamic_segment_membership"])
        has_segments = target.kind == "segment" or (target.kind == "selection" and bool(target.segment_ids))
        if dynamic != has_segments:
            return False
        if dynamic:
            members: tuple[str, ...] = ()
        else:
            members = clients.resolve_members_sync(target)
        expected = standing_fingerprint(schedule, registry, members, dynamic)
        return hmac.compare_digest(str(grant["fingerprint"]), expected)
    except (sqlite3.Error, OSError, DBAPIError):
        if propagate_transient:
            raise
        return False
    except Exception:
        # Directory/definition failure cannot create authority. No identifiers or
        # raw directory errors are exposed by this predicate.
        return False
