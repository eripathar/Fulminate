from __future__ import annotations

import json
import sqlite3
from typing import Any

from Application.tool_runtime.contracts import ApprovalSnapshot, ResolvedToolTarget, TaskRecord, utc_now
class TaskTargetStoreMixin:
    async def add_task_targets(
        self, task_id: str, targets: tuple[ResolvedToolTarget, ...], status: str = "working"
    ) -> None:
        await self._run(self._add_task_targets_sync, task_id, targets, status)

    async def replace_task_targets(
        self, task_id: str, targets: tuple[ResolvedToolTarget, ...], status: str
    ) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM task_targets WHERE task_id=?", (task_id,))
                conn.executemany(
                    "INSERT INTO task_targets(task_id, ordinal, client_id, login_id, portal_type, status, message) VALUES (?, ?, ?, ?, ?, ?, '') ON CONFLICT(task_id, client_id) DO NOTHING",
                    [(task_id, index, target.client_id, target.login_id, target.portal_type, status)
                     for index, target in enumerate(targets)],
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        await self.owner_call(operation)

    def _add_task_targets_sync(
        self, task_id: str, targets: tuple[ResolvedToolTarget, ...], status: str
    ) -> None:
        self._connection().executemany(
            """
            INSERT INTO task_targets(
                task_id, ordinal, client_id, login_id, portal_type, status, message
            ) VALUES (?, ?, ?, ?, ?, ?, '')
            ON CONFLICT(task_id, client_id) DO NOTHING
            """,
            [
                (task_id, index, target.client_id, target.login_id, target.portal_type, status)
                for index, target in enumerate(targets)
            ],
        )

    async def update_task_target(self, task_id: str, client_id: str, status: str, message: str = "") -> None:
        await self._run(self._update_task_target_sync, task_id, client_id, status, message)

    def _update_task_target_sync(self, task_id: str, client_id: str, status: str, message: str) -> None:
        self._connection().execute(
            "UPDATE task_targets SET status=?, message=? WHERE task_id=? AND client_id=?",
            (status, message, task_id, client_id),
        )

    async def list_task_targets(self, task_id: str) -> list[dict[str, Any]]:
        return await self._run(self._list_task_targets_sync, task_id)

    def _list_task_targets_sync(self, task_id: str) -> list[dict[str, Any]]:
        rows = self._connection().execute(
            "SELECT ordinal, client_id, login_id, portal_type, status, message "
            "FROM task_targets WHERE task_id=? ORDER BY ordinal",
            (task_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def _row_to_task(self, row: sqlite3.Row) -> TaskRecord:
        keys = set(row.keys())
        snapshot_data = (
            json.loads(row["approval_snapshot_json"] or "{}")
            if "approval_snapshot_json" in keys
            else {}
        )
        target_rows = [
            dict(item)
            for item in self._connection().execute(
                "SELECT ordinal, client_id, status, message FROM task_targets "
                "WHERE task_id=? ORDER BY ordinal",
                (row["task_id"],),
            ).fetchall()
        ]
        return TaskRecord(
            task_id=row["task_id"],
            call_id=row["call_id"],
            tool_ref=row["tool_ref"],
            source=row["source"],
            caller_label=str(row["caller_label"]) if "caller_label" in keys else "",
            principal_id=str(row["principal_id"]) if "principal_id" in keys else "",
            status=row["status"],
            status_message=row["status_message"],
            approval_status=row["approval_status"],
            input_requests=json.loads(row["input_requests_json"] or "{}"),
            result=json.loads(row["result_json"] or "{}"),
            error=json.loads(row["error_json"] or "{}"),
            target_results=tuple(target_rows),
            ttl_ms=row["ttl_ms"],
            poll_interval_ms=int(row["poll_interval_ms"]),
            approval_snapshot=(
                ApprovalSnapshot.model_validate(snapshot_data) if snapshot_data else None
            ),
            approved_at=str(row["approved_at"]) if "approved_at" in keys else "",
            execution_deadline=(
                str(row["execution_deadline"]) if "execution_deadline" in keys else ""
            ),
            created_at=row["created_at"],
            last_updated_at=row["last_updated_at"],
        )
