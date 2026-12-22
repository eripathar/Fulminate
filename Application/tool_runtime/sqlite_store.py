from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, TypeVar

from Application.tool_runtime.contracts import (
    ApprovalSnapshot,
    ResolvedToolCall,
    ResolvedToolTarget,
    ToolCallProposal,
    ToolSource,
    TaskRecord,
    new_id,
    thaw,
    utc_now,
)
from Application.tool_runtime.task_config import TASK_HISTORY_RETENTION_DAYS, TASK_POLL_INTERVAL_MS
from Application.tool_runtime.redaction import redact_runtime_value, sanitize_proposal_arguments
from Application.tool_runtime.approval_store import ApprovalStoreMixin
from Application.tool_runtime.sqlite_migrations import migrate, prune_database_backups
from Application.tool_runtime.task_target_store import TaskTargetStoreMixin
from Application.tool_runtime.permission_store import ToolPermissionStoreMixin

T = TypeVar("T")
TOOL_HISTORY_RETENTION_DAYS = TASK_HISTORY_RETENTION_DAYS
TERMINAL_TASK_STATES = ("completed", "failed", "cancelled")
class ToolRuntimeStore(ApprovalStoreMixin, TaskTargetStoreMixin, ToolPermissionStoreMixin):
    """Single-owner SQLite store for non-tax control metadata."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tool_runtime-db")
        self._conn: sqlite3.Connection | None = None

    async def _run(self, func: Callable[..., T], *args: Any) -> T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._run_with_change_sync, func, *args)

    def _run_with_change_sync(self, func: Callable[..., T], *args: Any) -> T:
        conn = self._connection()
        before = conn.total_changes
        statements: list[str] = []
        conn.set_trace_callback(statements.append)
        try:
            result = func(*args)
        finally:
            if self._conn is conn:
                conn.set_trace_callback(None)
            changed = self._conn is conn and conn.total_changes != before
            last_write = max((index for index, sql in enumerate(statements)
                              if sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE"))), default=-1)
            last_rollback = max((index for index, sql in enumerate(statements)
                                 if sql.lstrip().upper().startswith("ROLLBACK")), default=-1)
            if changed and last_write > last_rollback:
                from Application.tool_runtime.change_wake import runtime_change_wake
                runtime_change_wake.publish()
        return result

    async def owner_call(self, operation: Callable[[sqlite3.Connection], T]) -> T:
        return await self._run(self._owner_call_sync, operation)

    def _owner_call_sync(self, operation: Callable[[sqlite3.Connection], T]) -> T:
        return operation(self._connection())

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        return self._conn

    async def initialize(self) -> None:
        await self._run(self._initialize_sync)

    def _initialize_sync(self) -> None:
        migrate(self._connection(), self.path)
        prune_database_backups(self.path)

    async def prune_history(self, retention_days: int = TOOL_HISTORY_RETENTION_DAYS) -> int:
        return await self._run(self._prune_history_sync, retention_days)

    def _prune_history_sync(self, retention_days: int) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, int(retention_days)))).isoformat()
        conn = self._connection()
        placeholders = ",".join("?" for _ in TERMINAL_TASK_STATES)
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                f"DELETE FROM tasks WHERE status IN ({placeholders}) AND last_updated_at < ? "
                "AND task_id NOT IN (SELECT task_id FROM schedule_occurrences WHERE task_id <> '')",
                (*TERMINAL_TASK_STATES, cutoff),
            )
            removed = int(cursor.rowcount)
            conn.execute(
                "DELETE FROM tool_calls WHERE created_at < ? "
                "AND NOT EXISTS (SELECT 1 FROM tasks WHERE tasks.call_id=tool_calls.call_id)",
                (cutoff,),
            )
            conn.execute("DELETE FROM mcp_access_grants WHERE expires_at < ?", (datetime.now(timezone.utc).isoformat(),))
            conn.execute("COMMIT")
            return removed
        except Exception:
            conn.execute("ROLLBACK")
            raise

    async def close(self) -> None:
        await self._run(self._close_sync)
        self._executor.shutdown(wait=True, cancel_futures=True)

    def _close_sync(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    async def save_proposal(self, proposal: ToolCallProposal, call_id: str) -> None:
        await self._run(self._save_proposal_sync, proposal, call_id)

    def _save_proposal_sync(self, proposal: ToolCallProposal, call_id: str) -> None:
        sanitized_args = sanitize_proposal_arguments(thaw(proposal.arguments))
        self._connection().execute(
            """
            INSERT INTO tool_calls(
                call_id, proposal_id, proposal_hash, tool_ref, source, source_request_id,
                target_hint, period_hint, arguments_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                call_id,
                proposal.proposal_id,
                proposal.proposal_hash,
                proposal.tool_ref,
                proposal.source,
                proposal.source_request_id,
                "",
                str(redact_runtime_value(proposal.raw_period)),
                json.dumps(sanitized_args, separators=(",", ":"), sort_keys=True),
                proposal.created_at,
            ),
        )

    async def create_task(
        self,
        *,
        call_id: str,
        tool_ref: str,
        source: str,
        caller_label: str = "",
        principal_id: str = "",
        status: str,
        status_message: str = "",
        approval_status: str = "not_required",
        idempotency_key: str = "",
        approval_snapshot: ApprovalSnapshot | None = None,
        resolved_call: ResolvedToolCall | None = None,
    ) -> TaskRecord:
        return await self._run(
            self._create_task_sync,
            call_id,
            tool_ref,
            source,
            caller_label,
            principal_id,
            status,
            status_message,
            approval_status,
            idempotency_key,
            approval_snapshot,
            resolved_call,
        )

    def _create_task_sync(
        self,
        call_id: str,
        tool_ref: str,
        source: str,
        caller_label: str,
        principal_id: str,
        status: str,
        status_message: str,
        approval_status: str,
        idempotency_key: str,
        approval_snapshot: ApprovalSnapshot | None,
        resolved_call: ResolvedToolCall | None,
    ) -> TaskRecord:
        task_id = new_id("task")
        now = utc_now()
        self._connection().execute(
            """
            INSERT INTO tasks(
                task_id, call_id, tool_ref, source, caller_label, principal_id, status,
                status_message, approval_status, input_requests_json, result_json, error_json,
                ttl_ms, poll_interval_ms,
                idempotency_key, approval_mode, approval_decision,
                approval_policy_version, tool_safety_fingerprint, model_profile,
                approval_snapshot_json, resolved_json, approved_at, execution_deadline,
                created_at, last_updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '{}', '{}', NULL, ?,
                      ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?)
            """,
            (
                task_id, call_id, tool_ref, source, caller_label, principal_id, status,
                status_message, approval_status, TASK_POLL_INTERVAL_MS, idempotency_key,
                approval_snapshot.mode if approval_snapshot else "ask",
                approval_snapshot.decision if approval_snapshot else "require_approval",
                approval_snapshot.policy_version if approval_snapshot else 1,
                approval_snapshot.tool_safety_fingerprint if approval_snapshot else "",
                approval_snapshot.model_profile if approval_snapshot else "custom",
                json.dumps(
                    approval_snapshot.model_dump(mode="json") if approval_snapshot else {},
                    separators=(",", ":"),
                    sort_keys=True,
                ),
                json.dumps(
                    resolved_call.model_dump(mode="json") if resolved_call else {},
                    separators=(",", ":"),
                    sort_keys=True,
                ),
                now, now,
            ),
        )
        return TaskRecord(
            task_id=task_id,
            call_id=call_id,
            tool_ref=tool_ref,
            source=source,
            caller_label=caller_label,
            principal_id=principal_id,
            status=status,
            status_message=status_message,
            approval_status=approval_status,
            approval_snapshot=approval_snapshot,
            created_at=now,
            last_updated_at=now,
        )

    async def update_resolved_call(self, task_id: str, call: ResolvedToolCall) -> bool:
        payload = json.dumps(call.model_dump(mode="json"), separators=(",", ":"), sort_keys=True)

        def operation(conn: sqlite3.Connection) -> bool:
            cursor = conn.execute(
                "UPDATE tasks SET resolved_json=?, last_updated_at=? WHERE task_id=?",
                (payload, utc_now(), task_id),
            )
            return cursor.rowcount == 1

        return await self.owner_call(operation)

    async def update_task(
        self,
        task_id: str,
        *,
        status: str,
        status_message: str = "",
        result: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
        approval_status: str | None = None,
        input_requests: dict[str, Any] | None = None,
    ) -> TaskRecord | None:
        return await self._run(
            self._update_task_sync, task_id, status, status_message, result or {}, error or {},
            approval_status, input_requests,
        )

    def _update_task_sync(
        self,
        task_id: str,
        status: str,
        status_message: str,
        result: dict[str, Any],
        error: dict[str, Any],
        approval_status: str | None,
        input_requests: dict[str, Any] | None,
    ) -> TaskRecord | None:
        now = utc_now()
        safe_result = redact_runtime_value(result)
        safe_error = redact_runtime_value(error)
        current = self._connection().execute(
            "SELECT approval_status, input_requests_json FROM tasks WHERE task_id=?", (task_id,)
        ).fetchone()
        if current is None:
            return None
        next_approval = approval_status or str(current["approval_status"])
        next_requests = input_requests if input_requests is not None else json.loads(current["input_requests_json"] or "{}")
        conn = self._connection()
        cursor = conn.execute(
            """
            UPDATE tasks
            SET status=?, status_message=?, approval_status=?, input_requests_json=?,
                result_json=?, error_json=?, last_updated_at=?
            WHERE task_id=?
            """,
            (
                status, status_message, next_approval,
                json.dumps(next_requests, separators=(",", ":"), sort_keys=True),
                json.dumps(safe_result, separators=(",", ":"), sort_keys=True),
                json.dumps(safe_error, separators=(",", ":"), sort_keys=True), now, task_id,
            ),
        )
        return self._get_task_sync(task_id) if cursor.rowcount else None

    async def get_task(self, task_id: str) -> TaskRecord | None:
        await self.expire_stale_tasks(task_id)
        return await self._run(self._get_task_sync, task_id)

    def _get_task_sync(self, task_id: str) -> TaskRecord | None:
        row = self._connection().execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        return self._row_to_task(row) if row else None

    async def list_tasks(self, limit: int = 50) -> list[TaskRecord]:
        await self.expire_stale_tasks()
        return await self._run(self._list_tasks_sync, max(1, min(200, int(limit))))

    async def list_tasks_page(
        self, limit: int, cursor: str = "", *, source: ToolSource, principal_id: str,
    ) -> tuple[list[TaskRecord], bool]:
        await self.expire_stale_tasks()
        return await self._run(
            self._list_tasks_page_sync, max(1, min(12, int(limit))), cursor, source, principal_id,
        )

    def _list_tasks_page_sync(
        self, limit: int, cursor: str, source: ToolSource, principal_id: str,
    ) -> tuple[list[TaskRecord], bool]:
        conn = self._connection()
        if cursor:
            marker = conn.execute(
                "SELECT created_at FROM tasks WHERE task_id=? AND source=? AND principal_id=?",
                (cursor, source, principal_id),
            ).fetchone()
            if marker is None:
                return [], False
            rows = conn.execute(
                "SELECT * FROM tasks WHERE source=? AND principal_id=? AND (created_at, task_id) < (?, ?) "
                "ORDER BY created_at DESC, task_id DESC LIMIT ?",
                (source, principal_id, marker["created_at"], cursor, limit + 1),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE source=? AND principal_id=? ORDER BY created_at DESC, task_id DESC LIMIT ?",
                (source, principal_id, limit + 1),
            ).fetchall()
        return [self._row_to_task(row) for row in rows[:limit]], len(rows) > limit

    def _list_tasks_sync(self, limit: int) -> list[TaskRecord]:
        rows = self._connection().execute(
            "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [self._row_to_task(row) for row in rows]

    async def find_task_by_idempotency(self, key: str) -> TaskRecord | None:
        await self.expire_stale_tasks()
        return await self._run(self._find_task_by_idempotency_sync, key)

    def _find_task_by_idempotency_sync(self, key: str) -> TaskRecord | None:
        if not key:
            return None
        row = self._connection().execute(
            """
            SELECT * FROM tasks
            WHERE idempotency_key=? AND status IN ('working', 'input_required')
            ORDER BY created_at DESC LIMIT 1
            """,
            (key,),
        ).fetchone()
        return self._row_to_task(row) if row else None

    async def find_task_by_source_request(
        self,
        source_request_id: str,
        *,
        source: str,
    ) -> TaskRecord | None:
        return await self._run(
            self._find_task_by_source_request_sync,
            source_request_id,
            source,
        )

    async def source_request_matches(
        self, source_request_id: str, *, source: str, tool_ref: str, arguments: dict[str, Any]
    ) -> bool:
        expected = json.dumps(
            sanitize_proposal_arguments(arguments), separators=(",", ":"), sort_keys=True
        )
        return await self._run(
            lambda: bool(self._connection().execute(
                """
                SELECT 1 FROM tool_calls
                WHERE source_request_id=? AND source=? AND tool_ref=? AND arguments_json=?
                LIMIT 1
                """,
                (source_request_id, source, tool_ref, expected),
            ).fetchone())
        )

    def _find_task_by_source_request_sync(
        self,
        source_request_id: str,
        source: str,
    ) -> TaskRecord | None:
        row = self._connection().execute(
            """
            SELECT r.*
            FROM tasks r
            JOIN tool_calls c ON c.call_id=r.call_id
            WHERE c.source_request_id=? AND r.source=?
            ORDER BY r.created_at DESC
            LIMIT 1
            """,
            (source_request_id, source),
        ).fetchone()
        return self._row_to_task(row) if row else None
