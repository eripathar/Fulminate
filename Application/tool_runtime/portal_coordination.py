from __future__ import annotations

import sqlite3
from typing import Any

from Application.tool_runtime.contracts import utc_now


class PortalTaskCoordinator:
    """Coordinates interactive runs with the single GST portal execution lane."""

    def __init__(self, runtime_store) -> None:
        self.runtime_store = runtime_store

    async def active_schedule_task(self, login_id: str, portal_type: str) -> str:
        def operation(conn: sqlite3.Connection) -> str:
            row = conn.execute(
                """
                SELECT r.task_id FROM tasks r
                JOIN task_targets t ON t.task_id=r.task_id
                JOIN dispatch_queue q ON q.task_id=r.task_id
                WHERE r.source='schedule' AND r.status='working' AND q.queue_state='running'
                  AND t.login_id=? AND t.portal_type=?
                ORDER BY r.created_at LIMIT 1
                """,
                (login_id, portal_type),
            ).fetchone()
            return str(row["task_id"]) if row else ""

        return await self.runtime_store.owner_call(operation)

    async def hold_manual(self, task_id: str, blocker_task_id: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    UPDATE tasks
                    SET status_message='An automated schedule is using the GST portal.',
                        last_updated_at=?
                    WHERE task_id=? AND status='working'
                    """,
                    (utc_now(), task_id),
                )
                conn.execute(
                    """
                    INSERT INTO portal_task_controls(
                        task_id, blocker_task_id, resolution, updated_at
                    ) VALUES (?, ?, 'pending', ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        blocker_task_id=excluded.blocker_task_id,
                        resolution='pending',
                        updated_at=excluded.updated_at
                    """,
                    (task_id, blocker_task_id, utc_now()),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self.runtime_store.owner_call(operation)

    async def blocker_for(self, task_id: str) -> dict[str, Any] | None:
        def operation(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                """
                SELECT c.blocker_task_id, c.resolution, r.status AS blocker_status
                FROM portal_task_controls c
                LEFT JOIN tasks r ON r.task_id=c.blocker_task_id
                WHERE c.task_id=?
                """,
                (task_id,),
            ).fetchone()
            return dict(row) if row else None

        return await self.runtime_store.owner_call(operation)

    async def request_pause(self, manual_task_id: str) -> str:
        def operation(conn: sqlite3.Connection) -> str:
            row = conn.execute(
                "SELECT blocker_task_id FROM portal_task_controls WHERE task_id=?",
                (manual_task_id,),
            ).fetchone()
            if not row:
                return ""
            blocker = str(row["blocker_task_id"])
            conn.execute(
                """
                INSERT INTO portal_task_controls(
                    task_id, pause_requested, paused_for_task_id, resolution, updated_at
                ) VALUES (?, 1, ?, 'pause', ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    pause_requested=1, paused_for_task_id=excluded.paused_for_task_id,
                    resolution='pause', updated_at=excluded.updated_at
                """,
                (blocker, manual_task_id, utc_now()),
            )
            conn.execute(
                "UPDATE portal_task_controls SET resolution='pause', updated_at=? WHERE task_id=?",
                (utc_now(), manual_task_id),
            )
            return blocker

        return await self.runtime_store.owner_call(operation)

    async def pause_requested(self, task_id: str) -> str:
        def operation(conn: sqlite3.Connection) -> str:
            row = conn.execute(
                """
                SELECT paused_for_task_id FROM portal_task_controls
                WHERE task_id=? AND pause_requested=1
                """,
                (task_id,),
            ).fetchone()
            return str(row["paused_for_task_id"]) if row else ""

        return await self.runtime_store.owner_call(operation)

    async def apply_pause(self, blocker_task_id: str, manual_task_id: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    UPDATE tasks SET
                        status_message='Paused after the current item for an interactive download.',
                        last_updated_at=? WHERE task_id=? AND status='working'
                    """,
                    (utc_now(), blocker_task_id),
                )
                conn.execute(
                    "UPDATE dispatch_queue SET queue_state='paused' WHERE task_id=?",
                    (blocker_task_id,),
                )
                conn.execute(
                    """
                    UPDATE tasks SET status_message='Automated task paused; interactive download queued.',
                        last_updated_at=? WHERE task_id=? AND status='working'
                    """,
                    (utc_now(), manual_task_id),
                )
                conn.execute(
                    "UPDATE dispatch_queue SET queue_state='queued' WHERE task_id=?",
                    (manual_task_id,),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self.runtime_store.owner_call(operation)

    async def release_after_cancel(self, manual_task_id: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE tasks SET status_message='Automated task cancelled; interactive download queued.',
                    last_updated_at=? WHERE task_id=? AND status='working'
                """,
                (utc_now(), manual_task_id),
            )
            conn.execute(
                "UPDATE dispatch_queue SET queue_state='queued' WHERE task_id=?",
                (manual_task_id,),
            )
            conn.execute(
                "UPDATE portal_task_controls SET resolution='cancel', updated_at=? WHERE task_id=?",
                (utc_now(), manual_task_id),
            )

        await self.runtime_store.owner_call(operation)

    async def resume_blocker(self, manual_task_id: str) -> str:
        def operation(conn: sqlite3.Connection) -> str:
            row = conn.execute(
                """
                SELECT task_id FROM portal_task_controls
                WHERE paused_for_task_id=? AND pause_requested=1
                """,
                (manual_task_id,),
            ).fetchone()
            if not row:
                return ""
            blocker = str(row["task_id"])
            conn.execute(
                """
                UPDATE tasks SET status_message='Resuming after interactive download.', last_updated_at=?
                WHERE task_id=? AND status='working'
                """,
                (utc_now(), blocker),
            )
            conn.execute(
                "UPDATE dispatch_queue SET queue_state='queued' WHERE task_id=?",
                (blocker,),
            )
            conn.execute(
                """
                UPDATE portal_task_controls
                SET pause_requested=0, paused_for_task_id='', resolution='resumed', updated_at=?
                WHERE task_id=?
                """,
                (utc_now(), blocker),
            )
            return blocker

        return await self.runtime_store.owner_call(operation)
