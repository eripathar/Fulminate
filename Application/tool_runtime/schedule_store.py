from __future__ import annotations

import json
import sqlite3
from typing import Any

from Application.tool_runtime.contracts import canonical_json, new_id, utc_now
from Application.tool_runtime.schedule_records import ScheduleRecord
from Application.tool_runtime.schedule_authorization import grant_is_current
from Application.tool_runtime.sqlite_store import ToolRuntimeStore
from Application.tool_runtime.schedule_occurrence_store import ScheduleOccurrenceStoreMixin


def _canonical_target(value: dict[str, Any]) -> str:
    target = dict(value)
    if target.get("kind") == "selection":
        target["client_ids"] = sorted(set(target.get("client_ids", ())))
        target["segment_ids"] = sorted(set(target.get("segment_ids", ())))
    return canonical_json(target)


def _to_record(row: sqlite3.Row) -> ScheduleRecord:
    return ScheduleRecord(
        schedule_id=row["schedule_id"],
        name=row["name"],
        tool_ref=row["tool_ref"],
        target=json.loads(row["target_json"]),
        period=json.loads(row["period_json"]),
        arguments=json.loads(row["arguments_json"]),
        cron=row["cron"],
        trigger_kind=row["trigger_kind"],
        run_at=row["run_at"],
        timezone=row["timezone"],
        misfire_policy=row["misfire_policy"],
        revision=int(row["revision"]),
        enabled=bool(row["enabled"]),
        reminder_enabled=bool(row["reminder_enabled"]),
        reminder_minutes=int(row["reminder_minutes"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        owner_id=row["owner_id"] if "owner_id" in row.keys() else "",
    )


class ScheduleStore(ScheduleOccurrenceStoreMixin):
    def __init__(self, runtime_store: ToolRuntimeStore, registry=None, clients=None) -> None:
        self.runtime_store = runtime_store
        self.registry = registry
        self.clients = clients

    async def create(self, payload: dict[str, Any]) -> ScheduleRecord:
        schedule_id, now = new_id("sch"), utc_now()

        def operation(conn: sqlite3.Connection) -> ScheduleRecord:
            conn.execute(
                """
                INSERT INTO schedules(
                    schedule_id, name, tool_ref, target_json, period_json, arguments_json,
                    cron, trigger_kind, run_at, timezone, misfire_policy, revision, enabled,
                    reminder_enabled, reminder_minutes, created_at, updated_at, owner_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?, ?, ?)
                """,
                (
                    schedule_id,
                    payload["name"],
                    payload["tool_ref"],
                    _canonical_target(payload["target"]),
                    canonical_json(payload["period"]),
                    canonical_json(payload.get("arguments", {})),
                    payload["cron"],
                    payload.get("trigger_kind", "cron"),
                    payload.get("run_at", ""),
                    payload["timezone"],
                    payload["misfire_policy"],
                    int(payload.get("reminder_enabled", False)),
                    int(payload.get("reminder_minutes", 15)),
                    now,
                    now,
                    str(payload.get("owner_id", "")),
                ),
            )
            return _to_record(conn.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone())

        return await self.runtime_store.owner_call(operation)

    async def get(self, schedule_id: str) -> ScheduleRecord | None:
        def operation(conn):
            row = conn.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
            return _to_record(row) if row else None

        return await self.runtime_store.owner_call(operation)

    async def list(self, *, enabled_only: bool = False) -> list[ScheduleRecord]:
        def operation(conn):
            sql = "SELECT * FROM schedules"
            if enabled_only:
                sql += " WHERE enabled=1"
            sql += " ORDER BY created_at"
            return [_to_record(row) for row in conn.execute(sql).fetchall()]

        return await self.runtime_store.owner_call(operation)

    async def update(self, schedule_id: str, expected_revision: int, values: dict[str, Any],
                     claim_owner: str = "") -> ScheduleRecord | None:
        execution_values = {
            key: value for key, value in values.items()
            if key in {"cron", "trigger_kind", "run_at", "timezone", "target", "arguments"} and value is not None
        }
        reminder_values = {
            key: value for key, value in values.items()
            if key in {"name", "reminder_enabled", "reminder_minutes"} and value is not None
        }

        def operation(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
                if not row:
                    conn.execute("COMMIT")
                    return None
                if int(row["revision"]) != expected_revision:
                    raise ValueError("Schedule revision changed. Reload and try again.")
                allowed = dict(execution_values)
                if "target" in allowed:
                    allowed["target_json"] = _canonical_target(allowed.pop("target"))
                if "arguments" in allowed:
                    allowed["arguments_json"] = canonical_json(allowed.pop("arguments"))
                allowed.update({key: int(value) if key in {"reminder_enabled", "reminder_minutes"} else value for key, value in reminder_values.items()})
                changed = {key: value for key, value in allowed.items() if row[key] != value}
                if claim_owner and not row["owner_id"]:
                    changed["owner_id"] = claim_owner  # L16: re-saving records the owner.
                execution_changed = any(key in {"cron", "trigger_kind", "run_at", "timezone", "target_json", "arguments_json"} for key in changed)
                if changed:
                    assignments = ", ".join(f"{key}=?" for key in changed)
                    if execution_changed:
                        conn.execute(f"UPDATE schedules SET {assignments}, revision=revision+1, enabled=0, updated_at=? WHERE schedule_id=?", (*changed.values(), utc_now(), schedule_id))
                        conn.execute("UPDATE schedule_grants SET revoked_at=? WHERE schedule_id=? AND revoked_at=''", (utc_now(), schedule_id))
                    else:
                        conn.execute(f"UPDATE schedules SET {assignments}, updated_at=? WHERE schedule_id=?", (*changed.values(), utc_now(), schedule_id))
                record = _to_record(conn.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone())
                conn.execute("COMMIT")
                return record
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return await self.runtime_store.owner_call(operation)

    async def delete(self, schedule_id: str, expected_revision: int) -> ScheduleRecord | None:
        def operation(conn):
            row = conn.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone()
            if not row:
                return None
            if int(row["revision"]) != expected_revision:
                raise ValueError("Schedule revision changed. Reload and try again.")
            pending = conn.execute(
                """
                SELECT 1 FROM schedule_occurrences o
                LEFT JOIN tasks r ON r.task_id=o.task_id
                WHERE o.schedule_id=? AND COALESCE(r.status, o.status) IN (
                    'reserved', 'preparing', 'awaiting_approval', 'queued',
                    'waiting_for_automation', 'running', 'paused', 'action_required',
                    'conflict_waiting', 'stopping'
                ) LIMIT 1
                """,
                (schedule_id,),
            ).fetchone()
            if pending:
                raise ValueError("Cannot delete a schedule with a pending or active run.")
            record = _to_record(row)
            conn.execute("DELETE FROM schedules WHERE schedule_id=?", (schedule_id,))
            return record

        return await self.runtime_store.owner_call(operation)

    async def grant(self, schedule: ScheduleRecord, fingerprint: str, dynamic: bool) -> str:
        grant_id, now = new_id("grant"), utc_now()

        def operation(conn):
            conn.execute(
                "UPDATE schedule_grants SET revoked_at=? WHERE schedule_id=? AND revoked_at=''",
                (now, schedule.schedule_id),
            )
            conn.execute(
                """
                INSERT INTO schedule_grants(
                    grant_id, schedule_id, revision, fingerprint,
                    dynamic_segment_membership, revoked_at, created_at
                ) VALUES (?, ?, ?, ?, ?, '', ?)
                """,
                (grant_id, schedule.schedule_id, schedule.revision, fingerprint, int(dynamic), now),
            )
            return grant_id

        return await self.runtime_store.owner_call(operation)

    async def has_grant(self, schedule_id: str, revision: int) -> bool:
        return await self.store_grant_is_current(schedule_id, revision)

    async def has_standing_grant(self, schedule_id: str, revision: int) -> bool:
        return await self.store_grant_is_current(schedule_id, revision)

    async def store_grant_is_current(self, schedule_id: str, revision: int) -> bool:
        return await self.runtime_store.owner_call(
            lambda conn: grant_is_current(conn, schedule_id, revision, self.registry, self.clients, propagate_transient=True)
        )

    async def revoke(self, schedule_id: str) -> None:
        await self.runtime_store.owner_call(
            lambda conn: conn.execute(
                "UPDATE schedule_grants SET revoked_at=? WHERE schedule_id=? AND revoked_at=''",
                (utc_now(), schedule_id),
            )
        )

    async def retire_one_time(self, schedule_id: str, revision: int) -> None:
        """Retire the clock, preserving already prepared work and its authority."""
        def operation(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM schedules WHERE schedule_id=? AND revision=? AND trigger_kind='date' AND enabled=1", (schedule_id, revision)).fetchone()
                if row:
                    now = utc_now()
                    conn.execute("INSERT OR IGNORE INTO schedule_events(event_id,schedule_id,revision,event_type,fire_time_utc,due_at,payload_json,created_at) VALUES(?,?,?,'one_time_retired',?,?,?,?)",
                                 (new_id("sevt"), schedule_id, revision, row["run_at"], now, "{}", now))
                    conn.execute("UPDATE schedules SET enabled=0, updated_at=? WHERE schedule_id=? AND revision=?", (now, schedule_id, revision))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        await self.runtime_store.owner_call(operation)

    async def is_retired_one_time(self, schedule_id: str, revision: int, fire_time: str) -> bool:
        return await self.runtime_store.owner_call(lambda conn: bool(conn.execute(
            "SELECT 1 FROM schedule_events e JOIN schedules s ON s.schedule_id=e.schedule_id AND s.revision=e.revision "
            "WHERE e.schedule_id=? AND e.revision=? AND e.event_type='one_time_retired' "
            "AND e.fire_time_utc=? AND s.trigger_kind='date' AND s.run_at=?",
            (schedule_id, revision, fire_time, fire_time),
        ).fetchone()))

    async def set_enabled(self, schedule_id: str, enabled: bool, *,
                          startup_failure_reason: str | None = None) -> ScheduleRecord | None:
        def operation(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                if not enabled:
                    now = utc_now()
                    conn.execute("DELETE FROM schedule_events WHERE schedule_id=? AND event_type='one_time_retired'", (schedule_id,))
                    conn.execute(
                        """
                        UPDATE approvals SET status='withdrawn', updated_at=?
                        WHERE status='pending' AND task_id IN (
                          SELECT task_id FROM schedule_occurrences
                          WHERE schedule_id=? AND status='awaiting_approval' AND task_id<>''
                        )
                        """, (now, schedule_id),
                    )
                    conn.execute(
                        """
                        UPDATE tasks SET status='cancelled',
                            status_message='Withdrawn because the schedule was paused.',
                            approval_status='rejected', last_updated_at=?
                        WHERE status='working' AND approval_status='pending' AND task_id IN (
                          SELECT task_id FROM schedule_occurrences WHERE schedule_id=?
                        )
                        """, (now, schedule_id),
                    )
                    conn.execute(
                        """
                        UPDATE schedule_occurrences SET status='rejected', updated_at=?
                        WHERE schedule_id=? AND status IN ('reserved','preparing','awaiting_approval','conflict_waiting','stopping')
                        """, (now, schedule_id),
                    )
                    conn.execute("DELETE FROM schedule_events WHERE schedule_id=? AND event_type IN ('reminder','approval_required','conflict')", (schedule_id,))
                cursor = conn.execute(
                    "UPDATE schedules SET enabled=?, updated_at=? WHERE schedule_id=?",
                    (int(enabled), utc_now(), schedule_id),
                )
                if not cursor.rowcount:
                    conn.execute("ROLLBACK")
                    return None
                record = _to_record(conn.execute("SELECT * FROM schedules WHERE schedule_id=?", (schedule_id,)).fetchone())
                if not enabled and startup_failure_reason is not None:
                    now = utc_now()
                    conn.execute(
                        "INSERT INTO schedule_events(event_id,schedule_id,revision,event_type,fire_time_utc,due_at,payload_json,created_at) "
                        "VALUES(?,?,?,'startup_recovery_failed',?,?,?,?)",
                        (new_id("sevt"), schedule_id, record.revision, now, now,
                         canonical_json({"reason": startup_failure_reason}), now),
                    )
                conn.execute("COMMIT")
                return record
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return await self.runtime_store.owner_call(operation)
