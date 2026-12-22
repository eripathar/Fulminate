from __future__ import annotations
import sqlite3
from Application.tool_runtime.contracts import utc_now
RESUME_INTERRUPTED_RUNS_ON_STARTUP = False

class DispatchRecoveryStoreMixin:
    async def recover_startup(self) -> int:
        def operation(conn: sqlite3.Connection) -> int:
            now = utc_now()
            # Notice sync depends on an in-memory Fulminate job.  It cannot be
            # resumed after a sidecar restart, unlike item-backed downloads.
            # Also clean up the older generic interrupted state that made a
            # new identical sync look active indefinitely.
            interrupted_notice_sync = conn.execute(
                """
                UPDATE tasks
                SET status='failed',
                    status_message='Notice fetch was interrupted by restart; start a new fetch.',
                    error_json='{"code":"execution_interrupted"}', last_updated_at=?
                WHERE tool_ref='fetch_notices@1'
                  AND status='working'
                  AND task_id IN (SELECT task_id FROM dispatch_queue WHERE queue_state='running')
                """,
                (now,),
            )
            if not RESUME_INTERRUPTED_RUNS_ON_STARTUP:
                cursor = conn.execute(
                    """
                    UPDATE tasks
                    SET status='failed',
                        status_message='Previous execution was interrupted; prepare this request again.',
                        error_json='{"code":"execution_interrupted"}', last_updated_at=?
                    WHERE status='working'
                      AND task_id IN (SELECT task_id FROM dispatch_queue WHERE queue_state='running')
                    """,
                    (now,),
                )
                return interrupted_notice_sync.rowcount + cursor.rowcount

            cursor = conn.execute(
                """
                UPDATE tasks
                SET status='working',
                    status_message=CASE
                        WHEN EXISTS(
                            SELECT 1 FROM task_items i
                            WHERE i.task_id=tasks.task_id
                              AND i.status IN ('queued', 'retry_wait')
                        ) THEN 'Resuming remaining items after restart.'
                        ELSE 'Previous execution was interrupted; review before retrying.'
                    END,
                    last_updated_at=?
                WHERE status='working'
                  AND task_id IN (SELECT task_id FROM dispatch_queue WHERE queue_state='running')
                """,
                (now,),
            )
            return interrupted_notice_sync.rowcount + cursor.rowcount

        return await self.runtime_store.owner_call(operation)

