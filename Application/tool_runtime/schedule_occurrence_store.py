from __future__ import annotations

import json
import sqlite3
from hashlib import sha256

from Application.mdlog import log_md
from typing import Any

from Application.tool_runtime.contracts import canonical_json, new_id, utc_now
from Application.tool_runtime.schedule_records import ScheduleRecord


class ScheduleOccurrenceStoreMixin:
    async def reconcile_submission(self, occurrence_id: str) -> dict[str, Any]:
        """Attach durable work after interruption, without submitting it again."""
        def operation(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                occurrence = conn.execute("SELECT * FROM schedule_occurrences WHERE occurrence_id=?", (occurrence_id,)).fetchone()
                if occurrence is None:
                    raise ValueError("Schedule occurrence was not found.")
                request_id = f"{occurrence['schedule_id']}:{occurrence['revision']}:{occurrence['fire_time_utc']}"
                task = conn.execute(
                    "SELECT t.*, q.queue_state FROM tasks t JOIN tool_calls c ON c.call_id=t.call_id "
                    "LEFT JOIN dispatch_queue q ON q.task_id=t.task_id "
                    "WHERE t.source='schedule' AND (c.source_request_id=? OR t.task_id=?) ORDER BY t.created_at DESC LIMIT 1",
                    (request_id, occurrence["task_id"]),
                ).fetchone()
                now = utc_now()
                task_id = str(task["task_id"]) if task else ""
                status = str(task["status"]) if task else "failed"
                note = "Saved run needs review; it was not submitted again."
                if task and status == "working":
                    if task["queue_state"] in {"queued", "running", "paused"}:
                        status = str(task["queue_state"])
                        note = "Recovered the existing dispatched run."
                    elif conn.execute("SELECT 1 FROM approvals WHERE task_id=? AND status='pending'", (task_id,)).fetchone():
                        status = "awaiting_approval"
                        note = "Recovered the existing approval request."
                    else:
                        # Absence of a queue is not proof that external work never
                        # started. Hold the task using an existing public state.
                        conn.execute("UPDATE tasks SET status='input_required', status_message=?, error_json=?, last_updated_at=? WHERE task_id=? AND status='working'",
                                     ("Submission outcome could not be confirmed. Review before running again.", canonical_json({"code": "submission_uncertain"}), now, task_id))
                        status = "action_required"
                if occurrence["status"] not in {"completed", "failed", "cancelled", "skipped", "rejected"}:
                    conn.execute("UPDATE schedule_occurrences SET task_id=?, status=?, resolution_note=?, updated_at=? WHERE occurrence_id=?",
                                 (task_id, status, note, now, occurrence_id))
                elif task_id:
                    conn.execute("UPDATE schedule_occurrences SET task_id=?, updated_at=? WHERE occurrence_id=?", (task_id, now, occurrence_id))
                conn.execute("COMMIT")
                return {"task_id": task_id, "status": status}
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return await self.runtime_store.owner_call(operation)

    async def transition_waiting(self, occurrence_id: str, status: str) -> dict[str, Any] | None:
        """One transaction decides between recovery and a user's waiting decision."""
        if status not in {"preparing", "skipped", "stopping", "conflict_waiting"}:
            raise ValueError("Invalid conflict transition.")
        def operation(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM schedule_occurrences WHERE occurrence_id=?", (occurrence_id,)).fetchone()
                if row is None or row["status"] not in {"conflict_waiting", "stopping"}:
                    conn.execute("COMMIT")
                    return None
                events = [dict(event) for event in conn.execute("SELECT * FROM schedule_events WHERE event_type='conflict' AND schedule_id=?", (row["schedule_id"],))
                          if json.loads(event["payload_json"]).get("occurrence_id") == occurrence_id]
                changed = conn.execute("UPDATE schedule_occurrences SET status=?, updated_at=? WHERE occurrence_id=? AND status=?",
                                       (status, utc_now(), occurrence_id, row["status"])).rowcount
                if changed and status in {"preparing", "skipped"}:
                    conn.executemany("DELETE FROM schedule_events WHERE event_id=?", [(event["event_id"],) for event in events])
                conn.execute("COMMIT")
                return {**dict(row), "status": status, "waiting_status": row["status"], "conflict_events": events} if changed else None
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return await self.runtime_store.owner_call(operation)

    async def restore_waiting_claim(self, claim: dict[str, Any]) -> None:
        """Release only definitely unsubmitted, still-authorized preparation."""
        from Application.tool_runtime.schedule_authorization import grant_is_current
        def operation(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM schedule_occurrences WHERE occurrence_id=?", (claim["occurrence_id"],)).fetchone()
                request_id = f"{claim['schedule_id']}:{claim['revision']}:{claim['fire_time_utc']}"
                task = conn.execute("SELECT 1 FROM tasks t JOIN tool_calls c ON c.call_id=t.call_id WHERE t.source='schedule' AND c.source_request_id=?", (request_id,)).fetchone()
                if task:
                    conn.execute("COMMIT")
                    return False
                schedule = conn.execute("SELECT * FROM schedules WHERE schedule_id=? AND revision=?", (claim["schedule_id"], claim["revision"])).fetchone()
                retired = conn.execute("SELECT 1 FROM schedule_events WHERE schedule_id=? AND revision=? AND event_type='one_time_retired' AND fire_time_utc=?", (claim["schedule_id"], claim["revision"], claim["fire_time_utc"])).fetchone()
                authorized = schedule is not None and grant_is_current(conn, claim["schedule_id"], claim["revision"], self.registry, self.clients, propagate_transient=True)
                executable = authorized and (claim["occurrence_kind"] != "cron" or schedule["enabled"] or retired)
                if row and row["status"] == "preparing" and not row["task_id"]:
                    conn.execute("UPDATE schedule_occurrences SET status=?, updated_at=? WHERE occurrence_id=? AND status='preparing' AND task_id=''",
                                 (claim["waiting_status"] if executable else "rejected", utc_now(), claim["occurrence_id"]))
                    if executable:
                        for event in claim["conflict_events"]:
                            columns = tuple(event)
                            conn.execute(f"INSERT OR IGNORE INTO schedule_events ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", tuple(event.values()))
                conn.execute("COMMIT")
                return True
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        if not await self.runtime_store.owner_call(operation):
            await self.reconcile_submission(claim["occurrence_id"])

    async def complete_claim(self, occurrence_id: str, task_id: str, status: str) -> None:
        await self.runtime_store.owner_call(lambda conn: conn.execute(
            "UPDATE schedule_occurrences SET task_id=?, status=CASE WHEN status='preparing' THEN ? ELSE status END, updated_at=? WHERE occurrence_id=?",
            (task_id, status, utc_now(), occurrence_id)))

    async def reserve_occurrence(
        self,
        schedule: ScheduleRecord,
        fire_time_utc: str,
        *,
        occurrence_kind: str,
        periods: tuple[str, ...],
        snapshot: dict[str, Any],
        resolution_note: str,
    ) -> dict[str, Any]:
        occurrence_id = new_id("occ")

        def operation(conn):
            conn.execute(
                """
                UPDATE schedule_occurrences
                SET status=(SELECT status FROM tasks WHERE tasks.task_id=schedule_occurrences.task_id), updated_at=?
                WHERE task_id<>'' AND EXISTS (
                    SELECT 1 FROM tasks WHERE tasks.task_id=schedule_occurrences.task_id
                      AND tasks.status IN ('completed','failed','cancelled')
                )
                """,
                (utc_now(),),
            )
            pending = conn.execute(
                """
                SELECT * FROM schedule_occurrences
                WHERE schedule_id=? AND revision=? AND status IN (
                    'reserved','preparing','awaiting_approval','queued',
                    'waiting_for_automation','running','paused','action_required','conflict_waiting','stopping'
                ) AND (periods_json=? OR (?='manual' AND occurrence_kind='manual'))
                ORDER BY created_at LIMIT 1
                """,
                (schedule.schedule_id, schedule.revision, canonical_json(periods), occurrence_kind),
            ).fetchone()
            if pending:
                # Preserve the existing same-period overlap policy. Distinct-fire
                # history/consolidation is deferred with the catch-up workflow.
                return {**dict(pending), "existing": True}
            try:
                conn.execute(
                    """
                    INSERT INTO schedule_occurrences(
                        occurrence_id, schedule_id, revision, fire_time_utc,
                        task_id, status, occurrence_kind, periods_json, snapshot_json,
                        resolution_note, updated_at, created_at
                    ) VALUES (?, ?, ?, ?, '', 'reserved', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        occurrence_id, schedule.schedule_id, schedule.revision, fire_time_utc,
                        occurrence_kind, canonical_json(periods), canonical_json(snapshot),
                        resolution_note, utc_now(), utc_now(),
                    ),
                )
            except sqlite3.IntegrityError:
                row = conn.execute(
                    "SELECT * FROM schedule_occurrences WHERE schedule_id=? AND revision=? AND fire_time_utc=?",
                    (schedule.schedule_id, schedule.revision, fire_time_utc),
                ).fetchone()
                return {**dict(row), "existing": True} if row else {"existing": True}
            row = conn.execute(
                "SELECT * FROM schedule_occurrences WHERE occurrence_id=?", (occurrence_id,)
            ).fetchone()
            return {**dict(row), "existing": False}

        occurrence = await self.runtime_store.owner_call(operation)
        reference = sha256(str(occurrence.get("occurrence_id", "")).encode()).hexdigest()[:12]
        log_md("info", f"Schedule occurrence={reference} | trigger={occurrence_kind} | revision={schedule.revision} | periods={periods} | duplicate={bool(occurrence.get('existing'))}")
        return occurrence

    async def complete_occurrence(self, occurrence_id: str, task_id: str, status: str) -> None:
        occurrence_ref = sha256(occurrence_id.encode()).hexdigest()[:12]
        run_ref = sha256(task_id.encode()).hexdigest()[:12] if task_id else "none"
        log_md("info", f"Schedule occurrence={occurrence_ref} | run={run_ref} | dispatch={status}")
        await self.runtime_store.owner_call(
            lambda conn: conn.execute(
                "UPDATE schedule_occurrences SET task_id=?, status=?, updated_at=? WHERE occurrence_id=?",
                (task_id, status, utc_now(), occurrence_id),
            )
        )

    async def occurrences(self, schedule_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return await self.runtime_store.owner_call(
            lambda conn: [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT o.occurrence_id, o.schedule_id, o.revision, o.fire_time_utc,
                           o.task_id, COALESCE(r.status, o.status) AS status,
                           o.occurrence_kind, o.periods_json, o.resolution_note,
                           o.created_at, o.updated_at
                    FROM schedule_occurrences o
                    LEFT JOIN tasks r ON r.task_id=o.task_id
                    WHERE o.schedule_id=?
                    ORDER BY fire_time_utc DESC LIMIT ?
                    """,
                    (schedule_id, max(1, min(200, limit))),
                ).fetchall()
            ]
        )

    async def recoverable_occurrences(self) -> list[dict[str, Any]]:
        return await self.runtime_store.owner_call(
            lambda conn: [
                dict(row) for row in conn.execute(
                    "SELECT * FROM schedule_occurrences WHERE status IN ('reserved','preparing') ORDER BY created_at"
                ).fetchall()
            ]
        )

    async def waiting_occurrences(self) -> list[dict[str, Any]]:
        return await self.runtime_store.owner_call(
            lambda conn: [dict(row) for row in conn.execute(
                "SELECT * FROM schedule_occurrences WHERE status IN ('conflict_waiting','stopping') ORDER BY fire_time_utc"
            ).fetchall()]
        )

    async def occurrence(self, occurrence_id: str) -> dict[str, Any] | None:
        return await self.runtime_store.owner_call(
            lambda conn: (
                dict(row) if (row := conn.execute(
                    "SELECT * FROM schedule_occurrences WHERE occurrence_id=?", (occurrence_id,)
                ).fetchone()) else None
            )
        )

    async def set_occurrence_status(self, occurrence_id: str, status: str) -> None:
        reference = sha256(occurrence_id.encode()).hexdigest()[:12]
        log_md("info", f"Schedule occurrence={reference} | state={status}")
        await self.runtime_store.owner_call(
            lambda conn: conn.execute(
                "UPDATE schedule_occurrences SET status=?, updated_at=? WHERE occurrence_id=?",
                (status, utc_now(), occurrence_id),
            )
        )

    async def active_run(self, schedule_id: str, *, before_occurrence: str = "") -> str:
        def operation(conn):
            row = conn.execute(
                """
                SELECT o.task_id FROM schedule_occurrences o
                JOIN tasks r ON r.task_id=o.task_id
                WHERE o.schedule_id=? AND o.occurrence_id<>? AND (
                    r.status IN ('queued','waiting_for_automation','running','paused','action_required')
                    OR (r.status IN ('working','input_required') AND r.approval_status<>'pending')
                ) ORDER BY o.fire_time_utc LIMIT 1
                """,
                (schedule_id, before_occurrence),
            ).fetchone()
            return str(row[0]) if row else ""
        return await self.runtime_store.owner_call(operation)

    async def occurrence_for_run(self, task_id: str) -> dict[str, Any] | None:
        return await self.runtime_store.owner_call(
            lambda conn: (
                dict(row) if (row := conn.execute(
                    "SELECT * FROM schedule_occurrences WHERE task_id=?", (task_id,)
                ).fetchone()) else None
            )
        )

    async def clear_conflict_event(self, occurrence_id: str) -> None:
        await self.runtime_store.owner_call(
            lambda conn: conn.execute(
                "DELETE FROM schedule_events WHERE event_type='conflict' AND payload_json LIKE ?",
                (f'%"occurrence_id":"{occurrence_id}"%',),
            )
        )

    async def create_event(
        self,
        schedule: ScheduleRecord,
        *,
        event_type: str,
        fire_time_utc: str,
        due_at: str,
        payload: dict[str, Any],
    ) -> bool:
        inserted = await self.runtime_store.owner_call(
            lambda conn: conn.execute(
                """
                INSERT OR IGNORE INTO schedule_events(
                    event_id, schedule_id, revision, event_type, fire_time_utc,
                    due_at, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id("sevt"), schedule.schedule_id, schedule.revision, event_type,
                    fire_time_utc, due_at, canonical_json(payload), utc_now(),
                ),
            ).rowcount
        )
        return inserted == 1

    async def pause_after_startup_failure(self, schedule_id: str, reason: str) -> ScheduleRecord | None:
        return await self.set_enabled(schedule_id, False, startup_failure_reason=reason)

    async def readable_events(self, now: str) -> list[dict[str, Any]]:
        def operation(conn):
            rows = conn.execute(
                """
                SELECT event_id, schedule_id, event_type, fire_time_utc, due_at, payload_json
                FROM schedule_events
                WHERE due_at<=? AND (event_type<>'reminder' OR fire_time_utc>?)
                ORDER BY due_at
                """,
                (now, now),
            ).fetchall()
            return [{**dict(row), "payload": json.loads(row["payload_json"])} for row in rows]
        return await self.runtime_store.owner_call(operation)
