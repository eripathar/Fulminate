from __future__ import annotations
import json
import sqlite3
from sqlalchemy.exc import DBAPIError
from datetime import datetime, timedelta, timezone
from typing import Any
from Application.tool_runtime.approval_policy import snapshot_is_current
from Application.tool_runtime.schedule_authorization import grant_is_current, execution_window_current
from Application.tool_runtime.contracts import ApprovalSnapshot, ResolvedToolCall, utc_now
from Application.tool_runtime.definitions import effective_mcp_permission
from Application.tool_runtime.dispatch_recovery_store import DispatchRecoveryStoreMixin
from Application.tool_runtime.dispatch_retry_store import DispatchRetryStoreMixin
from Application.tool_runtime.permission_store import MCP_POLICY_KEY, STALE_MCP_WORK_MESSAGE
from Application.tool_runtime.principal_access import principal_may_run

PRINCIPAL_ACCESS_CHANGED = "Not started: the person who started this task no longer has access to every client in it."

class ScheduleAuthorizationUnavailable(Exception):
    """The current schedule grant could not be checked temporarily."""

class DurableDispatchStore(DispatchRecoveryStoreMixin, DispatchRetryStoreMixin):
    """Atomic queue and approval claims owned by the runtime SQLite connection."""

    def __init__(self, runtime_store, registry, clients=None, *, mcp_principal_id: str = "") -> None:
        self.runtime_store = runtime_store
        self.registry = registry
        self.clients = clients
        self._mcp_principal_id = mcp_principal_id
        self.schedule_dispatch_allowed = lambda: True

    async def enqueue(self, task_id: str, call: ResolvedToolCall) -> None:
        payload = json.dumps(call.model_dump(mode="json"), separators=(",", ":"), sort_keys=True)

        def operation(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("UPDATE tasks SET resolved_json=? WHERE task_id=?", (payload, task_id))
                conn.execute(
                    """
                    INSERT INTO dispatch_queue(task_id, resolved_json, queue_state, created_at)
                    VALUES (?, ?, 'queued', ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        resolved_json=excluded.resolved_json, queue_state='queued'
                    """,
                    (task_id, payload, utc_now()),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self.runtime_store.owner_call(operation)

    async def approve_and_enqueue(
        self,
        *,
        approval_id: str,
        task_id: str,
        call: ResolvedToolCall,
    ) -> bool:
        payload = json.dumps(call.model_dump(mode="json"), separators=(",", ":"), sort_keys=True)

        def operation(conn: sqlite3.Connection) -> bool:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if call.source == "schedule" and not self.schedule_dispatch_allowed():
                    conn.execute("ROLLBACK")
                    return False
                approved_at = datetime.now(timezone.utc)
                execution_deadline = approved_at + timedelta(hours=24)
                approval = conn.execute(
                    """
                    UPDATE approvals SET status='approved', updated_at=?
                    WHERE approval_id=? AND task_id=? AND status='pending'
                    """,
                    (utc_now(), approval_id, task_id),
                )
                if approval.rowcount != 1:
                    conn.execute("ROLLBACK")
                    return False
                task = conn.execute(
                    """
                    UPDATE tasks
                    SET status='working', status_message='Queued for execution.',
                        approval_status='approved', approved_at=?, execution_deadline=?,
                        resolved_json=?, last_updated_at=?
                    WHERE task_id=? AND status='working' AND approval_status='pending'
                    """,
                    (
                        approved_at.isoformat(timespec="seconds"),
                        execution_deadline.isoformat(timespec="seconds"),
                        payload,
                        approved_at.isoformat(timespec="seconds"),
                        task_id,
                    ),
                )
                if task.rowcount != 1:
                    conn.execute("ROLLBACK")
                    return False
                conn.execute(
                    """
                    INSERT INTO dispatch_queue(task_id, resolved_json, queue_state, created_at)
                    VALUES (?, ?, 'queued', ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        resolved_json=excluded.resolved_json, queue_state='queued'
                    """,
                    (
                        task_id,
                        payload,
                        utc_now(),
                    ),
                )
                conn.execute("COMMIT")
                return True
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return await self.runtime_store.owner_call(operation)

    async def claim_next(self) -> tuple[str, ResolvedToolCall] | None:
        def operation(conn: sqlite3.Connection) -> tuple[str, dict[str, Any]] | None:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    """
                    SELECT q.task_id, q.resolved_json, r.approval_snapshot_json,
                           r.source, r.principal_id, r.execution_deadline, c.source_request_id
                    FROM dispatch_queue q
                    JOIN tasks r ON r.task_id=q.task_id
                    JOIN tool_calls c ON c.call_id=r.call_id
                    WHERE r.status='working' AND q.queue_state='queued'
                      AND (? OR r.source<>'schedule')
                    ORDER BY r.created_at
                    LIMIT 1
                    """, (int(self.schedule_dispatch_allowed()),)
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return None
                call_data = json.loads(row["resolved_json"])
                call = ResolvedToolCall.model_validate(call_data)
                definition = self.registry.resolve(call.tool_name, call.tool_version)
                if row["source"] == "mcp":
                    message = ""
                    if row["principal_id"] != self._mcp_principal_id:
                        message = STALE_MCP_WORK_MESSAGE
                    elif definition is not None:
                        name = definition.ref.name
                        permission = conn.execute(
                            "SELECT permission FROM tool_permissions WHERE principal_id=? AND tool_name=?",
                            (MCP_POLICY_KEY, name),
                        ).fetchone()
                        if effective_mcp_permission(name, permission["permission"] if permission else None) == "off":
                            message = "Access denied: this MCP tool is Off."
                    if message:
                        conn.execute("UPDATE tasks SET status='cancelled', status_message=?, last_updated_at=? WHERE task_id=?", (message, utc_now(), row["task_id"]))
                        conn.execute("DELETE FROM dispatch_queue WHERE task_id=?", (row["task_id"],))
                        conn.execute("COMMIT")
                        return "__stale_policy__", {}
                try:
                    principal_ok = principal_may_run(row["source"], row["principal_id"], call.tool_name,
                                                     call.client_ids, self.clients)
                except (sqlite3.Error, OSError, DBAPIError) as exc:
                    raise ScheduleAuthorizationUnavailable() from exc
                if not principal_ok:
                    # By design: access is rechecked here, at the step boundary (L5).
                    conn.execute("UPDATE tasks SET status='failed', status_message=?, last_updated_at=? WHERE task_id=? AND status='working'",
                                 (PRINCIPAL_ACCESS_CHANGED, utc_now(), row["task_id"]))
                    conn.execute("DELETE FROM dispatch_queue WHERE task_id=?", (row["task_id"],))
                    conn.execute("COMMIT")
                    return "__stale_policy__", {}
                snapshot_data = json.loads(row["approval_snapshot_json"] or "{}")
                snapshot = ApprovalSnapshot.model_validate(snapshot_data) if snapshot_data else None
                standing_invalid = False
                if snapshot is not None and row["source"] == "schedule":
                    parts = str(row["source_request_id"] or "").split(":", 2)
                    if len(parts) != 3 or not parts[1].isdigit():
                        standing_invalid = True
                    else:
                        schedule_id, revision, fire = parts[0], int(parts[1]), parts[2]
                        schedule = conn.execute("SELECT enabled, trigger_kind, run_at FROM schedules WHERE schedule_id=? AND revision=?", (schedule_id, revision)).fetchone()
                        retired = conn.execute(
                            "SELECT 1 FROM schedule_events e JOIN schedule_occurrences o ON o.schedule_id=e.schedule_id AND o.revision=e.revision "
                            "WHERE e.schedule_id=? AND e.revision=? AND e.event_type='one_time_retired' "
                            "AND e.fire_time_utc=? AND o.fire_time_utc=? AND o.task_id=? AND o.occurrence_kind='cron'",
                            (schedule_id, revision, fire, fire, row["task_id"]),
                        ).fetchone()
                        try:
                            grant_current = bool(schedule) and grant_is_current(
                                conn, schedule_id, revision, self.registry, self.clients, propagate_transient=True
                            )
                        except (sqlite3.Error, OSError, DBAPIError) as exc:
                            raise ScheduleAuthorizationUnavailable() from exc
                        standing_invalid = (
                            not grant_current
                            or (snapshot.decision == "execute" and not schedule["enabled"] and not (schedule["trigger_kind"] == "date" and schedule["run_at"] == fire and retired))
                            or not execution_window_current(row["execution_deadline"])
                        )
                if (
                    definition is None
                    or snapshot is None
                    or not snapshot_is_current(snapshot, definition)
                    or standing_invalid
                ):
                    conn.execute(
                        """
                        UPDATE tasks
                        SET status='failed',
                            status_message='Approval rules changed; prepare and review this action again.',
                            last_updated_at=?
                        WHERE task_id=? AND status='working'
                        """,
                        (utc_now(), row["task_id"]),
                    )
                    conn.execute("DELETE FROM dispatch_queue WHERE task_id=?", (row["task_id"],))
                    conn.execute("COMMIT")
                    return "__stale_policy__", {}
                claimed = conn.execute(
                    """
                    UPDATE tasks SET status_message='Task started.', last_updated_at=?
                    WHERE task_id=? AND status='working'
                    """,
                    (utc_now(), row["task_id"]),
                )
                if claimed.rowcount != 1:
                    conn.execute("ROLLBACK")
                    return None
                conn.execute(
                    "UPDATE dispatch_queue SET queue_state='running' WHERE task_id=?",
                    (row["task_id"],),
                )
                conn.execute("COMMIT")
                return row["task_id"], call_data
            except Exception:
                conn.execute("ROLLBACK")
                raise

        claimed = await self.runtime_store.owner_call(operation)
        if claimed is None:
            return None
        if claimed[0] == "__stale_policy__":
            return await self.claim_next()
        return claimed[0], ResolvedToolCall.model_validate(claimed[1])


    async def cancel_queued(self, task_id: str) -> bool:
        def operation(conn: sqlite3.Connection) -> bool:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT status FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                if row is None:
                    conn.execute("ROLLBACK")
                    return False
                status = str(row["status"])
                if status == "cancelled":
                    conn.execute("DELETE FROM dispatch_queue WHERE task_id=?", (task_id,))
                    conn.execute("COMMIT")
                    return True
                if status not in {"working", "input_required"}:
                    conn.execute("ROLLBACK")
                    return False
                now = utc_now()
                conn.execute(
                    "UPDATE tasks SET status='cancelled', status_message='Task cancelled.', last_updated_at=? WHERE task_id=?",
                    (now, task_id),
                )
                conn.execute("DELETE FROM dispatch_queue WHERE task_id=?", (task_id,))
                conn.execute(
                    """
                    UPDATE task_items
                    SET status='cancelled', message='Cancelled by user.', retryable=0, updated_at=?
                    WHERE task_id=? AND status IN ('queued', 'retry_wait', 'running', 'action_required', 'failed')
                    """,
                    (now, task_id),
                )
                conn.execute("COMMIT")
                return True
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return await self.runtime_store.owner_call(operation)


    async def resolve_pending(
        self,
        *,
        task_id: str,
        approval_status: str,
        task_status: str,
        message: str,
    ) -> bool:
        """Atomically claim a pending approval and its awaiting run."""

        def operation(conn: sqlite3.Connection) -> bool:
            conn.execute("BEGIN IMMEDIATE")
            try:
                approval = conn.execute(
                    """
                    UPDATE approvals SET status=?, updated_at=?
                    WHERE task_id=? AND status='pending'
                    """,
                    (approval_status, utc_now(), task_id),
                )
                if approval.rowcount != 1:
                    conn.execute("ROLLBACK")
                    return False
                run = conn.execute(
                    """
                    UPDATE tasks SET status=?, status_message=?, approval_status=?, last_updated_at=?
                    WHERE task_id=? AND status='working' AND approval_status='pending'
                    """,
                    (task_status, message, approval_status, utc_now(), task_id),
                )
                if run.rowcount != 1:
                    conn.execute("ROLLBACK")
                    return False
                conn.execute("COMMIT")
                return True
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return await self.runtime_store.owner_call(operation)
