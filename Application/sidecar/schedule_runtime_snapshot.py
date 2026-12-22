from __future__ import annotations

import json
import sqlite3
from typing import Any

from Application.tool_runtime.contracts import utc_now
from Application.tool_runtime.schedule_store import _to_record


async def read_schedule_runtime_snapshot(runtime) -> dict[str, Any]:
    """Return one coherent, UI-only schedule overlay snapshot without Tasks."""
    schedules = runtime.schedules
    if not schedules.safety_controls_available:
        return {
            "schedules": [], "occurrences": [], "events": [],
            "scheduling_available": False,
            "safety_controls_available": False,
            "scheduling_message": schedules.availability_message,
        }
    now = utc_now()

    def operation(conn: sqlite3.Connection) -> dict[str, Any]:
        conn.execute("BEGIN")
        try:
            schedules = [
                _to_record(row).model_dump(mode="json")
                for row in conn.execute("SELECT * FROM schedules ORDER BY created_at").fetchall()
            ]
            occurrence_rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT o.occurrence_id, o.schedule_id, o.revision, o.fire_time_utc,
                           o.task_id, COALESCE(r.status, o.status) AS status,
                           o.occurrence_kind, o.periods_json, o.resolution_note,
                           o.created_at, o.updated_at,
                           ROW_NUMBER() OVER (
                               PARTITION BY o.schedule_id ORDER BY o.fire_time_utc DESC
                           ) AS row_number
                    FROM schedule_occurrences o
                    LEFT JOIN tasks r ON r.task_id=o.task_id
                ) WHERE row_number <= 50
                ORDER BY schedule_id, fire_time_utc DESC
                """
            ).fetchall()
            event_rows = conn.execute(
                """
                SELECT event_id, schedule_id, event_type, fire_time_utc, due_at, payload_json
                FROM schedule_events
                WHERE due_at<=? AND (event_type<>'reminder' OR fire_time_utc>?)
                ORDER BY due_at
                """,
                (now, now),
            ).fetchall()
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {
            "schedules": schedules,
            "occurrences": [
                {key: value for key, value in dict(row).items() if key != "row_number"}
                for row in occurrence_rows
            ],
            "events": [
                {**dict(row), "payload": json.loads(row["payload_json"])}
                for row in event_rows
            ],
            "scheduling_available": runtime.schedules.execution_available,
            "safety_controls_available": runtime.schedules.safety_controls_available,
            "scheduling_message": runtime.schedules.availability_message,
        }

    return await runtime.store.owner_call(operation)


async def filter_schedule_runtime_snapshot(runtime, snapshot: dict[str, Any], access) -> dict[str, Any]:
    """Keep only schedules this person may see (L4 owner or Admin; L11 every client granted)."""
    from Application.tool_runtime.schedule_access import schedule_visible

    visible = set()
    if access is not None:
        for schedule in snapshot.get("schedules", []):
            if await schedule_visible(access, schedule, runtime.clients):
                visible.add(str(schedule.get("schedule_id", "")))
    return {
        **snapshot,
        "schedules": [item for item in snapshot.get("schedules", []) if str(item.get("schedule_id", "")) in visible],
        "occurrences": [item for item in snapshot.get("occurrences", []) if str(item.get("schedule_id", "")) in visible],
        "events": [item for item in snapshot.get("events", []) if str(item.get("schedule_id", "")) in visible],
    }
