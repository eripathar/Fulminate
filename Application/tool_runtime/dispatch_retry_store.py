from __future__ import annotations
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any
from Application.tool_runtime.contracts import ResolvedToolCall, utc_now
from Application.tool_runtime.handler_result import HandlerResult

class DispatchRetryStoreMixin:
    async def retry_items_and_enqueue(
        self, task_id: str, item_ids: tuple[str, ...] = (),
    ) -> HandlerResult:
        def operation(conn: sqlite3.Connection) -> HandlerResult:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT status, execution_deadline, resolved_json FROM tasks WHERE task_id=?",
                    (task_id,),
                ).fetchone()
                if row is None:
                    conn.execute("ROLLBACK")
                    return HandlerResult("failed", "Task was not found.")
                if str(row["status"]) == "working" and conn.execute(
                    "SELECT 1 FROM dispatch_queue WHERE task_id=? AND queue_state='queued'", (task_id,)
                ).fetchone():
                    conn.execute("COMMIT")
                    return HandlerResult("succeeded", "Retry is already queued.")
                deadline = str(row["execution_deadline"] or "")
                if deadline and datetime.fromisoformat(deadline) <= datetime.now(timezone.utc):
                    conn.execute("ROLLBACK")
                    return HandlerResult(
                        "failed", "The approved execution window expired; prepare this request again."
                    )
                payload = str(row["resolved_json"] or "")
                try:
                    call = ResolvedToolCall.model_validate(json.loads(payload))
                except Exception:
                    conn.execute("ROLLBACK")
                    return HandlerResult(
                        "failed",
                        "This interrupted run cannot be resumed because its dispatch data is unavailable. Please create a new download request.",
                    )
                params: list[Any] = [utc_now(), task_id]
                item_filter = ""
                if item_ids:
                    placeholders = ",".join("?" for _ in item_ids)
                    item_filter = f" AND item_id IN ({placeholders})"
                    params.extend(item_ids)
                cursor = conn.execute(
                    """
                    UPDATE task_items
                    SET status='queued', message='Manual retry queued.', error_code='',
                        retryable=0, next_attempt_at='', updated_at=?
                    WHERE task_id=? AND status IN ('failed', 'action_required')
                      AND error_code<>'portal_identity_mismatch'
                    """ + item_filter,
                    params,
                )
                count = int(cursor.rowcount)
                if not count:
                    conn.execute("ROLLBACK")
                    return HandlerResult("failed", "No matching failed items can be retried.")
                now = utc_now()
                conn.execute(
                    "UPDATE tasks SET status='working', status_message=?, last_updated_at=? WHERE task_id=?",
                    (f"{count} item(s) queued for manual retry.", now, task_id),
                )
                conn.execute(
                    """
                    INSERT INTO dispatch_queue(task_id, resolved_json, queue_state, created_at)
                    VALUES (?, ?, 'queued', ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        resolved_json=excluded.resolved_json, queue_state='queued'
                    """,
                    (task_id, json.dumps(call.model_dump(mode="json"), separators=(",", ":"), sort_keys=True), now),
                )
                conn.execute("COMMIT")
                return HandlerResult("succeeded", f"{count} item(s) queued for manual retry.")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return await self.runtime_store.owner_call(operation)

