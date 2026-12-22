from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from Application.tool_runtime.contracts import ResolvedToolCall, new_id, utc_now

ITEM_RETRY_BACKOFF_SECONDS = 5
MAX_AUTOMATIC_ATTEMPTS = 2

_COMPLETE = {"succeeded", "skipped_existing", "unavailable"}
_TERMINAL = _COMPLETE | {"failed", "cancelled", "action_required"}


class TaskItemStore:
    def __init__(self, runtime_store) -> None:
        self.runtime_store = runtime_store

    async def ensure_manifest(self, task_id: str, call: ResolvedToolCall) -> list[dict[str, Any]]:
        artifacts = tuple(str(item) for item in call.arguments.get("artifacts", ("gstr2b_json",)))
        rows = [
            (new_id("item"), task_id, ordinal, client_id, period, artifact, utc_now(), utc_now())
            for ordinal, (client_id, period, artifact) in enumerate(
                (client_id, period, artifact)
                for client_id in (target.client_id for target in call.targets)
                for period in call.periods
                for artifact in artifacts
            )
        ]

        def operation(conn: sqlite3.Connection) -> None:
            conn.executemany(
                """
                INSERT INTO task_items(
                    item_id, task_id, ordinal, client_id, period, artifact,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)
                ON CONFLICT(task_id, client_id, period, artifact) DO NOTHING
                """,
                rows,
            )

        await self.runtime_store.owner_call(operation)
        return await self.list(task_id)

    async def list(self, task_id: str) -> list[dict[str, Any]]:
        def operation(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                """
                SELECT item_id, ordinal, client_id, period, artifact, status,
                       attempt_count, next_attempt_at, error_code, retryable,
                       message, created_at, updated_at
                FROM task_items WHERE task_id=? ORDER BY ordinal
                """,
                (task_id,),
            ).fetchall()
            return [dict(row) for row in rows]

        return await self.runtime_store.owner_call(operation)
    async def next_ready(self, task_id: str) -> dict[str, Any] | None:
        now = utc_now()

        def operation(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                """
                SELECT * FROM task_items
                WHERE task_id=?
                  AND (status='queued' OR (status='retry_wait' AND next_attempt_at<=?))
                ORDER BY ordinal LIMIT 1
                """,
                (task_id, now),
            ).fetchone()
            return dict(row) if row else None

        return await self.runtime_store.owner_call(operation)

    async def start(self, item_id: str) -> bool:
        def operation(conn: sqlite3.Connection) -> bool:
            cursor = conn.execute(
                """
                UPDATE task_items
                SET status='running', attempt_count=attempt_count+1,
                    next_attempt_at='', error_code='', retryable=0,
                    message='Download item started.', updated_at=?
                WHERE item_id=? AND status IN ('queued', 'retry_wait')
                """,
                (utc_now(), item_id),
            )
            return cursor.rowcount == 1

        return await self.runtime_store.owner_call(operation)

    async def start_mixed_gstr1_period(self, task_id: str, item: dict[str, Any]) -> list[dict[str, Any]]:
        """Claim ready items for one client and month when they include a mixed ZIP download."""
        now = utc_now()

        def operation(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            claimed = conn.execute(
                """
                WITH ready AS MATERIALIZED (
                    SELECT item_id, artifact FROM task_items
                    WHERE task_id=? AND client_id=? AND period=?
                      AND (status='queued' OR (status='retry_wait' AND next_attempt_at<=?))
                )
                UPDATE task_items SET status='running', attempt_count=attempt_count+1,
                    next_attempt_at='', error_code='', retryable=0,
                    message='Download item started.', updated_at=?
                WHERE item_id IN (SELECT item_id FROM ready)
                  AND EXISTS (SELECT 1 FROM ready WHERE item_id=?)
                  AND EXISTS (SELECT 1 FROM ready WHERE artifact='gstr1_zip')
                  AND EXISTS (SELECT 1 FROM ready WHERE artifact<>'gstr1_zip')
                RETURNING *
                """,
                (task_id, item["client_id"], item["period"], now, now, item["item_id"]),
            ).fetchall()
            return [
                {**dict(row), "attempt_count": row["attempt_count"] - 1}
                for row in sorted(claimed, key=lambda row: row["ordinal"])
            ]

        return await self.runtime_store.owner_call(operation)

    async def finish(
        self,
        item_id: str,
        *,
        status: str,
        message: str,
        error_code: str = "",
        retryable: bool = False,
    ) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE task_items
                SET status=?, message=?, error_code=?, retryable=?,
                    next_attempt_at='', updated_at=?
                WHERE item_id=?
                """,
                (status, message, error_code, int(retryable), utc_now(), item_id),
            )

        await self.runtime_store.owner_call(operation)

    async def update_progress(self, item_id: str, message: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE task_items SET message=?, updated_at=?
                WHERE item_id=? AND status='running'
                """,
                (message, utc_now(), item_id),
            )

        await self.runtime_store.owner_call(operation)

    async def retry_or_finish(
        self,
        item: dict[str, Any],
        *,
        message: str,
        error_code: str,
        retryable: bool,
    ) -> str:
        attempts = int(item.get("attempt_count", 0)) + 1
        if retryable and attempts < MAX_AUTOMATIC_ATTEMPTS:
            retry_at = (
                datetime.now(timezone.utc) + timedelta(seconds=ITEM_RETRY_BACKOFF_SECONDS)
            ).isoformat(timespec="seconds")

            def operation(conn: sqlite3.Connection) -> None:
                conn.execute(
                    """
                    UPDATE task_items
                    SET status='retry_wait', message=?, error_code=?, retryable=1,
                        next_attempt_at=?, updated_at=?
                    WHERE item_id=?
                    """,
                    (message, error_code, retry_at, utc_now(), item["item_id"]),
                )

            await self.runtime_store.owner_call(operation)
            return "retry_wait"
        await self.finish(
            item["item_id"],
            status="failed",
            message=message,
            error_code=error_code,
            retryable=retryable,
        )
        return "failed"

    async def block_client(self, task_id: str, client_id: str, message: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE task_items
                SET status='action_required', message=?, error_code='client_session_required',
                    retryable=0, updated_at=?
                WHERE task_id=? AND client_id=? AND status IN ('queued', 'retry_wait')
                """,
                (message, utc_now(), task_id, client_id),
            )

        await self.runtime_store.owner_call(operation)

    async def cancel_pending(self, task_id: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE task_items
                SET status='cancelled', message='Cancelled by user.', retryable=0, updated_at=?
                WHERE task_id=? AND status IN ('queued', 'retry_wait', 'running', 'action_required', 'failed')
                """,
                (utc_now(), task_id),
            )

        await self.runtime_store.owner_call(operation)

    async def retry(self, task_id: str, item_ids: tuple[str, ...] = ()) -> int:
        def operation(conn: sqlite3.Connection) -> int:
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
            return cursor.rowcount

        return await self.runtime_store.owner_call(operation)

    async def aggregate(self, task_id: str) -> tuple[str, str, dict[str, Any]]:
        items = await self.list(task_id)
        counts: dict[str, int] = {}
        for item in items:
            status = str(item["status"])
            counts[status] = counts.get(status, 0) + 1
        if any(status not in _TERMINAL for status in counts):
            return "running", "Task is active.", counts
        if counts.get("action_required"):
            status = "action_required"
        else:
            downloaded = counts.get("succeeded", 0)
            problems = counts.get("failed", 0) + counts.get("cancelled", 0)
            if counts.get("cancelled") and not downloaded:
                status = "cancelled"
            elif problems and downloaded:
                status = "completed_with_issues"
            elif counts.get("failed"):
                status = "failed"
            elif counts.get("cancelled"):
                status = "cancelled"
            elif items and counts.get("unavailable", 0) == len(items):
                status = "failed"
            else:
                status = "succeeded"
        summary = (
            f"{counts.get('succeeded', 0)} downloaded, "
            f"{counts.get('skipped_existing', 0)} skipped, "
            f"{counts.get('unavailable', 0)} unavailable, "
            f"{counts.get('failed', 0)} failed."
        )
        issues = [
            item for item in items
            if str(item["status"]) in {"failed", "action_required", "unavailable"}
        ]
        message = str(issues[0]["message"]) if len(issues) == 1 else summary
        return status, message, dict(counts)

    async def recover_running(self) -> int:
        def operation(conn: sqlite3.Connection) -> int:
            cursor = conn.execute(
                """
                UPDATE task_items
                SET status='action_required',
                    message='Previous portal execution was interrupted; review before retrying.',
                    error_code='execution_interrupted', retryable=0, updated_at=?
                WHERE status='running'
                """,
                (utc_now(),),
            )
            return cursor.rowcount

        return await self.runtime_store.owner_call(operation)

