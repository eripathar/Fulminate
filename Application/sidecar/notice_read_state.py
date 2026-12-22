from __future__ import annotations

from datetime import datetime
from typing import Dict, Iterable

import duckdb

from Application.business_rules.gstin_validation import normalize_gstin, validate_gstin
from fastapi import HTTPException


def _normalized_gstin(gstin: str) -> str:
    normalized = normalize_gstin(gstin)
    result = validate_gstin(normalized)
    if not result.is_valid:
        raise HTTPException(status_code=422, detail=result.message)
    return normalized


def read_states(gstin: str, conn: duckdb.DuckDBPyConnection) -> Dict[str, str]:
    normalized = _normalized_gstin(gstin)
    rows = conn.execute(
        "SELECT case_id, read_at FROM notice_read_state WHERE gstin = ?",
        [normalized],
    ).fetchall()
    return {str(case_id): str(read_at) for case_id, read_at in rows}


def update_read_states(
    gstin: str,
    case_ids: Iterable[str],
    read: bool,
    conn: duckdb.DuckDBPyConnection,
) -> Dict[str, str | None]:
    normalized = _normalized_gstin(gstin)
    identifiers = list(dict.fromkeys(str(case_id or "").strip() for case_id in case_ids if str(case_id or "").strip()))
    if not identifiers:
        raise HTTPException(status_code=422, detail="At least one notice is required.")
    conn.execute("BEGIN TRANSACTION")
    try:
        if read:
            timestamp = datetime.now().isoformat(timespec="seconds")
            for case_id in identifiers:
                conn.execute(
                    """INSERT INTO notice_read_state(gstin, case_id, read_at)
                       VALUES (?, ?, ?)
                       ON CONFLICT(gstin, case_id) DO UPDATE SET read_at=excluded.read_at""",
                    [normalized, case_id, timestamp],
                )
        else:
            for case_id in identifiers:
                conn.execute("DELETE FROM notice_read_state WHERE gstin = ? AND case_id = ?", [normalized, case_id])
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    stored = read_states(normalized, conn)
    return {case_id: stored.get(case_id) for case_id in identifiers}
