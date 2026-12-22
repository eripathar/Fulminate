from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Dict, Iterator, List

import duckdb
from fastapi import HTTPException

from Application.business_rules.gstin_validation import normalize_gstin, validate_gstin
from Application.sidecar.notice_models import (
    DocumentRecord,
    EditableField,
    HistoryEntry,
    NoticeEffectiveFieldsRequest,
    NoticeEffectiveFieldsResponse,
    NoticeRecord,
    NoticeOverlaysResponse,
)

_DB_READY = False
_DB_LOCK = Lock()
_EDITABLE_FIELDS: tuple[EditableField, ...] = (
    "notice_type", "description", "period", "issue_date", "due_date",
    "status_mode", "custom_status", "follow_up_type", "follow_up_custom_text",
    "follow_up_due_date", "assigned_to", "notes", "status", "timeline", "fy", "due",
)
_MAX_LENGTHS: Dict[str, int] = {
    "notice_type": 40,
    "description": 100,
    "period": 12,
    "issue_date": 10,
    "due_date": 10,
    "status_mode": 32,
    "custom_status": 30,
    "follow_up_type": 16,
    "follow_up_custom_text": 24,
    "follow_up_due_date": 10,
    "assigned_to": 40,
    "notes": 1000,
    "status": 40,
    "timeline": 32,
    "fy": 32,
    "due": 32,
}


def db_path() -> Path:
    default = Path(__file__).resolve().parent / "notices.db"
    return Path(os.environ.get("SIDECAR_NOTICES_DB_PATH", str(default)))


def initialize_notices_db() -> None:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(path))
    try:
        conn.execute("CREATE SEQUENCE IF NOT EXISTS notice_rows_id_seq")
        conn.execute("CREATE SEQUENCE IF NOT EXISTS history_id_seq")
        conn.execute("CREATE SEQUENCE IF NOT EXISTS notice_history_v2_id_seq")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS notices (
                notice_order_id TEXT PRIMARY KEY, gstin TEXT NOT NULL, pan TEXT NOT NULL,
                notice_type TEXT NOT NULL, issue_date TEXT NOT NULL, fy TEXT NOT NULL,
                due TEXT NOT NULL, timeline TEXT NOT NULL, status TEXT NOT NULL,
                accent TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS notice_rows (
                id BIGINT PRIMARY KEY DEFAULT nextval('notice_rows_id_seq'),
                notice_order_id TEXT NOT NULL REFERENCES notices(notice_order_id),
                doc_type TEXT NOT NULL, ref_number TEXT NOT NULL, issue_date TEXT NOT NULL,
                section TEXT NOT NULL, filename TEXT NOT NULL)"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS overrides (
                notice_order_id TEXT NOT NULL REFERENCES notices(notice_order_id),
                field_name TEXT NOT NULL, field_value TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (notice_order_id, field_name))"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS history (
                id BIGINT PRIMARY KEY DEFAULT nextval('history_id_seq'),
                notice_order_id TEXT NOT NULL REFERENCES notices(notice_order_id),
                edit_date TEXT NOT NULL, edit_time TEXT NOT NULL, daily_sequence INTEGER NOT NULL,
                edited_by TEXT NOT NULL, field_name TEXT NOT NULL, old_value TEXT DEFAULT '',
                new_value TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS notice_schema_metadata (
                schema_key TEXT PRIMARY KEY, schema_value TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS notice_overlays_v2 (
                gstin TEXT NOT NULL, case_id TEXT NOT NULL, gstin_folder TEXT NOT NULL DEFAULT '',
                field_name TEXT NOT NULL, field_value TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (gstin, case_id, field_name))"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS notice_history_v2 (
                id BIGINT PRIMARY KEY DEFAULT nextval('notice_history_v2_id_seq'),
                gstin TEXT NOT NULL, case_id TEXT NOT NULL, edit_date TEXT NOT NULL,
                edit_time TEXT NOT NULL, daily_sequence INTEGER NOT NULL, edited_by TEXT NOT NULL,
                field_name TEXT NOT NULL, old_value TEXT NOT NULL DEFAULT '',
                new_value TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS notice_read_state (
                gstin TEXT NOT NULL, case_id TEXT NOT NULL,
                read_at TIMESTAMPTZ NOT NULL,
                PRIMARY KEY (gstin, case_id))"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS notice_history_v2_lookup ON notice_history_v2(gstin, case_id, edit_date, daily_sequence)")
        conn.execute(
            """INSERT INTO notice_schema_metadata(schema_key, schema_value, updated_at)
               VALUES ('notice_overlay_schema_version', '2', now())
               ON CONFLICT(schema_key) DO UPDATE SET schema_value='2', updated_at=now()"""
        )
    finally:
        conn.close()


def ensure_notices_db() -> None:
    global _DB_READY
    if _DB_READY:
        return
    with _DB_LOCK:
        if not _DB_READY:
            initialize_notices_db()
            _DB_READY = True


def get_notices_db() -> Iterator[duckdb.DuckDBPyConnection]:
    ensure_notices_db()
    conn = duckdb.connect(str(db_path()))
    try:
        yield conn
    finally:
        conn.close()


def normalize_valid_gstin(value: str) -> str:
    normalized = normalize_gstin(value)
    result = validate_gstin(normalized)
    if not result.is_valid:
        raise HTTPException(status_code=422, detail=result.message)
    return normalized


def fetch_notice_or_404(notice_id: str, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM notices WHERE notice_order_id = ?", [notice_id]).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Notice {notice_id!r} not found")
    return dict(zip([d[0] for d in conn.description], row))


def fetch_notice_rows(notice_id: str, conn: duckdb.DuckDBPyConnection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT doc_type, ref_number, issue_date, section, filename
           FROM notice_rows WHERE notice_order_id = ? ORDER BY id""", [notice_id]
    ).fetchall()
    return [{"doc_type": r[0], "ref_number": r[1], "issue_date": r[2], "section": r[3], "filename": r[4]} for r in rows]


def fetch_legacy_overrides(notice_id: str, conn: duckdb.DuckDBPyConnection) -> Dict[str, str]:
    rows = conn.execute("SELECT field_name, field_value FROM overrides WHERE notice_order_id = ?", [notice_id]).fetchall()
    return {str(r[0]): str(r[1]) for r in rows}


def build_notice_response(notice_data: Dict[str, Any], overrides: Dict[str, str], rows: List[Dict[str, Any]]) -> NoticeRecord:
    effective = {**notice_data, **{field: value for field, value in overrides.items() if field != "notes"}}
    return NoticeRecord(
        notice_order_id=effective["notice_order_id"], gstin=effective["gstin"], pan=effective["pan"],
        notice_type=effective["notice_type"], issue_date=effective["issue_date"], fy=effective["fy"],
        due=effective["due"], timeline=effective["timeline"], status=effective["status"],
        accent=effective["accent"], notice_rows=[DocumentRecord(**row) for row in rows],
    )


def list_legacy_notices(conn: duckdb.DuckDBPyConnection) -> List[NoticeRecord]:
    rows = conn.execute("SELECT * FROM notices ORDER BY notice_order_id").fetchall()
    columns = [d[0] for d in conn.description]
    return [
        build_notice_response(
            dict(zip(columns, row)),
            fetch_legacy_overrides(str(row[0]), conn),
            fetch_notice_rows(str(row[0]), conn),
        )
        for row in rows
    ]


def list_v2_overlays(gstin: str, conn: duckdb.DuckDBPyConnection) -> NoticeOverlaysResponse:
    normalized = normalize_valid_gstin(gstin)
    rows = conn.execute(
        """SELECT case_id, field_name, field_value FROM notice_overlays_v2
           WHERE gstin = ? ORDER BY case_id, field_name""", [normalized]
    ).fetchall()
    cases: Dict[str, Dict[EditableField, str]] = {}
    for case_id, field_name, field_value in rows:
        if field_name in _EDITABLE_FIELDS:
            cases.setdefault(str(case_id), {})[field_name] = str(field_value)
    return NoticeOverlaysResponse(gstin=normalized, cases=cases)


def list_v2_history(gstin: str, case_id: str, conn: duckdb.DuckDBPyConnection) -> List[HistoryEntry]:
    normalized = normalize_valid_gstin(gstin)
    rows = conn.execute(
        """SELECT edit_date, edit_time, daily_sequence, edited_by, field_name, old_value, new_value
           FROM notice_history_v2 WHERE gstin = ? AND case_id = ?
           ORDER BY edit_date DESC, edit_time DESC, daily_sequence ASC""",
        [normalized, case_id],
    ).fetchall()
    return [
        HistoryEntry(edit_date=str(r[0]), edit_time=str(r[1]), daily_sequence=int(r[2]),
                     edited_by=str(r[3]), field_name=str(r[4]), old_value=str(r[5] or ""), new_value=str(r[6]))
        for r in rows
    ]


def update_effective_fields(
    case_id: str,
    payload: NoticeEffectiveFieldsRequest,
    conn: duckdb.DuckDBPyConnection,
) -> NoticeEffectiveFieldsResponse:
    normalized = normalize_valid_gstin(payload.gstin)
    if not str(case_id or "").strip():
        raise HTTPException(status_code=422, detail="Case ID is required.")
    base = {field: str(payload.base_values.get(field, "")) for field in _EDITABLE_FIELDS}
    current_overlays = dict(list_v2_overlays(normalized, conn).cases.get(case_id, {}))
    effective = {field: current_overlays.get(field, base[field]) for field in _EDITABLE_FIELDS}
    stale = {
        field: effective[field]
        for field, expected in payload.expected_effective_values.items()
        if field in _EDITABLE_FIELDS and effective[field] != str(expected)
    }
    if stale:
        raise HTTPException(status_code=409, detail={"message": "This notice changed after the editor was opened.", "effective_values": effective})

    updates = {field: str(value) for field, value in payload.updates.items() if field in _EDITABLE_FIELDS}
    for field, value in updates.items():
        maximum = _MAX_LENGTHS[field]
        if len(value) > maximum:
            raise HTTPException(status_code=422, detail=f"{field.replace('_', ' ').title()} must be {maximum} characters or fewer.")
    candidate = {**effective, **updates}
    if candidate.get("follow_up_type") == "none":
        updates["follow_up_due_date"] = ""
        candidate["follow_up_due_date"] = ""
    _validate_effective_updates(candidate)
    changed = [(field, effective[field], value) for field, value in updates.items() if value != effective[field]]
    if not changed:
        return NoticeEffectiveFieldsResponse(gstin=normalized, case_id=case_id, overrides=current_overlays, effective_values=effective)

    now = datetime.now()
    edit_date, edit_time = now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S")
    max_sequence = int(conn.execute(
        """SELECT COALESCE(MAX(daily_sequence), 0) FROM notice_history_v2
           WHERE gstin = ? AND case_id = ? AND edit_date = ?""", [normalized, case_id, edit_date]
    ).fetchone()[0])
    history: List[HistoryEntry] = []
    conn.execute("BEGIN TRANSACTION")
    try:
        for offset, (field, old_value, new_value) in enumerate(changed, start=1):
            if new_value == base[field]:
                conn.execute("DELETE FROM notice_overlays_v2 WHERE gstin=? AND case_id=? AND field_name=?", [normalized, case_id, field])
                current_overlays.pop(field, None)
            else:
                conn.execute(
                    """INSERT INTO notice_overlays_v2(gstin, case_id, gstin_folder, field_name, field_value, updated_at)
                       VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                       ON CONFLICT(gstin, case_id, field_name) DO UPDATE SET
                       gstin_folder=excluded.gstin_folder, field_value=excluded.field_value, updated_at=excluded.updated_at""",
                    [normalized, case_id, payload.gstin_folder, field, new_value],
                )
                current_overlays[field] = new_value
            entry = HistoryEntry(
                edit_date=edit_date, edit_time=edit_time, daily_sequence=max_sequence + offset,
                edited_by=payload.edited_by, field_name=field, old_value=old_value, new_value=new_value,
            )
            conn.execute(
                """INSERT INTO notice_history_v2
                   (gstin, case_id, edit_date, edit_time, daily_sequence, edited_by, field_name, old_value, new_value)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [normalized, case_id, entry.edit_date, entry.edit_time, entry.daily_sequence,
                 entry.edited_by, entry.field_name, entry.old_value, entry.new_value],
            )
            history.append(entry)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    effective = {field: current_overlays.get(field, base[field]) for field in _EDITABLE_FIELDS}
    return NoticeEffectiveFieldsResponse(
        gstin=normalized, case_id=case_id, overrides=current_overlays,
        effective_values=effective, history=history,
    )


def _validate_effective_updates(values: Dict[EditableField, str]) -> None:
    status_mode = values.get("status_mode")
    if status_mode and status_mode not in {"auto_due", "responded", "drop_order_received", "demand_order_received", "just_fyi", "custom"}:
        raise HTTPException(status_code=422, detail="Status mode is not valid.")
    follow_up_type = values.get("follow_up_type")
    if follow_up_type and follow_up_type not in {"none", "appeal", "payment", "hearing", "custom"}:
        raise HTTPException(status_code=422, detail="Follow-up type is not valid.")
    if status_mode == "custom" and not values.get("custom_status", "").strip():
        raise HTTPException(status_code=422, detail="Custom status is required.")
    if follow_up_type == "custom" and not values.get("follow_up_custom_text", "").strip():
        raise HTTPException(status_code=422, detail="Custom follow-up is required.")
    for field in ("issue_date", "due_date", "follow_up_due_date"):
        value = values.get(field, "")
        if value:
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"{field.replace('_', ' ').title()} must use YYYY-MM-DD.") from exc
