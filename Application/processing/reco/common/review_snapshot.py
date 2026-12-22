"""Disk-backed reconciliation review snapshots.

The worker writes a snapshot only after preparation has completed.  The
sidecar serves immutable, indexed ranges from the committed database.
"""
from __future__ import annotations

from datetime import datetime, timezone
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Iterable, Mapping

REVIEW_DATABASE_NAME = "review.sqlite3"
REVIEW_SESSION_SECONDS = 2 * 60 * 60
REVIEW_PAGE_LIMIT = 500

_STANDARD_PHASES = {
    "source_diagnostics": ("source_diagnostics", "portal", "info"),
    "amendment_trace_rows": ("amendment_trace", "portal", "fixed"),
    "missing_invoice_value_rows": ("missing_invoice_value", "books", "fixed"),
    "debit_note_sign_rows": ("debit_note_sign", "books", "fixed"),
    "negative_rows": ("negative", "books", "fixed"),
    "split_groups_without_date": ("grouping", "books", "group"),
    "tax_basis_rows": ("tax_basis", "books", "fixed"),
    "supplier_gstin_mapping_rows": ("supplier_gstin_mapping", "books", "fixed"),
    "minimal_ambiguous_groups": ("minimal_candidates", "books", "minimal"),
}
_RANDOM_PHASES = {
    "anchor_split_groups_without_date": ("grouping", "anchor", "group"),
    "satellite_split_groups_without_date": ("grouping", "satellite", "group"),
    "anchor_tax_basis_rows": ("tax_basis", "anchor", "fixed"),
    "satellite_tax_basis_rows": ("tax_basis", "satellite", "fixed"),
    "anchor_missing_invoice_value_rows": ("missing_invoice_value", "anchor", "fixed"),
    "satellite_missing_invoice_value_rows": ("missing_invoice_value", "satellite", "fixed"),
    "anchor_minimal_ambiguous_groups": ("minimal_candidates", "anchor", "minimal"),
    "satellite_minimal_ambiguous_groups": ("minimal_candidates", "satellite", "minimal"),
}


class ReviewSessionExpiredError(LookupError):
    pass


class ReviewSessionMismatchError(ValueError):
    pass


def utc_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def review_request_fingerprint(request: object) -> str:
    """Hash matching-relevant request inputs without logging their contents."""
    if hasattr(request, "model_dump"):
        has_import_ref = bool(getattr(request, "purchase_import_ref", None))
        payload = request.model_dump(  # type: ignore[union-attr]
            mode="json",
            exclude={"purchase_rows"} if has_import_ref else None,
        )
    else:
        payload = dict(request)  # type: ignore[arg-type]
    payload.pop("review_state", None)
    payload.pop("allow_missing_periods", None)
    payload.pop("allow_partial_sources", None)
    payload.pop("include_cancelled_einv", None)
    payload["input_files"] = [
        _content_identity(value) if key == "annual_8a_xlsx" else _file_identity(value)
        for key in (
            "purchase_register_xlsx", "annual_8a_xlsx", "purchase_source_path", "anchor_path", "satellite_1_path",
        )
        for value in [payload.get(key)]
        if value
    ]
    payload["annual_8a_paths_identity"] = [_content_identity(value) for value in payload.pop("annual_8a_paths", [])]
    two_b_overrides = list(payload.get("gstr2b_paths") or [])
    for key in ("gstr1_paths", "gstr2b_paths", "ewb_paths", "einv_paths"):
        payload[f"{key}_identity"] = [(_content_identity(value) if key == "gstr2b_paths" else _file_identity(value))
                                      for value in list(payload.pop(key, []) or [])]
    if payload.get("reco_kind") == "purchase_vs_2b":
        from Application.processing.source_files.select_files import select_files
        from Application.processing.ingestion.periods import get_fy_periods
        from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_file
        periods = list(payload.get("periods") or get_fy_periods(str(payload.get("fy") or "")))
        overridden = {str(inspect_gstr2b_json_file(Path(path)).get("period") or "") for path in two_b_overrides}
        periods = [period for period in periods if period not in overridden]
        selected = select_files(Path(str(payload["base_dir"])), str(payload["gstin_folder"]), periods,
                                "GSTR2B", "json", register=False).files
        payload["saved_2b_identity"] = {period: [_content_identity(path) for path in paths]
                                        for period, paths in sorted(selected.items())}
    purchase_rows = list(payload.pop("purchase_rows", []) or [])
    if purchase_rows:
        row_digest = sha256()
        for row in purchase_rows:
            row_digest.update(_json_bytes(row))
            row_digest.update(b"\n")
        payload["purchase_rows_digest"] = row_digest.hexdigest()
        payload["purchase_rows_count"] = len(purchase_rows)
    payload["review_contract_version"] = 1
    return sha256(_json_bytes(payload)).hexdigest()


def materialize_review_payload(
    payload: dict[str, Any],
    database_path: Path,
    *,
    session_id: str,
    request_fingerprint: str,
    now: float | None = None,
) -> dict[str, Any]:
    """Move review arrays from a service payload into an immutable SQLite snapshot."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return payload
    review_state = data.get("review_state")
    if not isinstance(review_state, dict):
        return payload

    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    database_path.unlink(missing_ok=True)
    created_at = float(time.time() if now is None else now)
    expires_at = created_at + REVIEW_SESSION_SECONDS
    compact_state = dict(review_state)
    manifests: list[dict[str, Any]] = []

    connection = sqlite3.connect(database_path)
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA synchronous=FULL")
        connection.executescript(
            """
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE phase_rows (
                phase_id TEXT NOT NULL,
                scope TEXT NOT NULL,
                position INTEGER NOT NULL,
                row_key TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY (phase_id, scope, position)
            );
            CREATE INDEX phase_row_key_idx ON phase_rows (phase_id, scope, row_key);
            CREATE TABLE group_members (
                scope TEXT NOT NULL,
                group_key TEXT NOT NULL,
                position INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY (scope, group_key, position)
            );
            """
        )
        for state_key, descriptor in {**_STANDARD_PHASES, **_RANDOM_PHASES}.items():
            rows = compact_state.pop(state_key, None)
            if not isinstance(rows, list):
                continue
            phase_id, scope, kind = descriptor
            manifest = _insert_phase(connection, phase_id, scope, kind, rows)
            manifests.append(manifest)

        compact_state["review_session_id"] = str(session_id)
        compact_state["review_expires_at"] = utc_iso(expires_at)
        compact_state["review_phases"] = manifests
        actionable_manifests = [manifest for manifest in manifests if manifest.get("kind") != "info"]
        compact_state["requires_input"] = bool(compact_state.get("requires_input") or actionable_manifests)
        metadata = {
            "schema_version": "1",
            "session_id": str(session_id),
            "request_fingerprint": str(request_fingerprint),
            "created_at_epoch": str(created_at),
            "expires_at_epoch": str(expires_at),
            "manifest_json": json.dumps(manifests, ensure_ascii=False, separators=(",", ":")),
        }
        connection.executemany("INSERT INTO metadata(key, value) VALUES (?, ?)", metadata.items())
        connection.commit()
    except Exception:
        connection.rollback()
        connection.close()
        database_path.unlink(missing_ok=True)
        raise
    finally:
        try:
            connection.close()
        except Exception:
            pass

    data["review_state"] = compact_state
    details = data.get("details")
    if isinstance(details, dict) and isinstance(details.get("review_state"), dict):
        details["review_state"] = compact_state
    return payload


def read_phase_page(
    database_path: Path,
    *,
    phase_id: str,
    scope: str,
    start: int,
    limit: int,
    now: float | None = None,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), REVIEW_PAGE_LIMIT))
    start = max(0, int(start))
    with _open_valid(database_path, now=now) as connection:
        total = int(connection.execute(
            "SELECT COUNT(*) FROM phase_rows WHERE phase_id=? AND scope=?",
            (phase_id, scope),
        ).fetchone()[0])
        records = connection.execute(
            """
            SELECT position, row_key, payload_json
            FROM phase_rows
            WHERE phase_id=? AND scope=? AND position>=?
            ORDER BY position
            LIMIT ?
            """,
            (phase_id, scope, start, limit),
        ).fetchall()
    return {
        "phase_id": phase_id,
        "scope": scope,
        "start": start,
        "limit": limit,
        "total": total,
        "rows": [
            {"position": int(position), "row_key": str(row_key), **json.loads(payload_json)}
            for position, row_key, payload_json in records
        ],
    }


def read_group_members(
    database_path: Path,
    *,
    scope: str,
    member_ref: str,
    start: int,
    limit: int,
    now: float | None = None,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), REVIEW_PAGE_LIMIT))
    start = max(0, int(start))
    with _open_valid(database_path, now=now) as connection:
        total = int(connection.execute(
            "SELECT COUNT(*) FROM group_members WHERE scope=? AND group_key=?",
            (scope, member_ref),
        ).fetchone()[0])
        records = connection.execute(
            """
            SELECT position, payload_json FROM group_members
            WHERE scope=? AND group_key=? AND position>=?
            ORDER BY position LIMIT ?
            """,
            (scope, member_ref, start, limit),
        ).fetchall()
    return {
        "scope": scope,
        "member_ref": member_ref,
        "start": start,
        "limit": limit,
        "total": total,
        "rows": [
            {"position": int(position), **json.loads(payload_json)}
            for position, payload_json in records
        ],
    }


def validate_review_session(
    database_path: Path,
    *,
    request_fingerprint: str,
    now: float | None = None,
) -> None:
    with _open_valid(database_path, now=now) as connection:
        stored = _metadata(connection).get("request_fingerprint", "")
    if stored != str(request_fingerprint):
        raise ReviewSessionMismatchError("Reconciliation inputs or settings changed. Prepare the review again.")


def _insert_phase(
    connection: sqlite3.Connection,
    phase_id: str,
    scope: str,
    kind: str,
    rows: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    signature = sha256()
    total = 0
    blocked = 0
    predicate_counts: dict[str, int] = {}
    row_buffer: list[tuple[object, ...]] = []
    member_buffer: list[tuple[object, ...]] = []
    for position, source in enumerate(rows):
        row = dict(source)
        row_key = _row_key(row, position)
        signature.update(row_key.encode("utf-8"))
        signature.update(b"\n")
        members = row.pop("members", None) if kind == "group" else None
        member_ref = sha256(f"{scope}\0{row_key}".encode("utf-8")).hexdigest()
        if isinstance(members, list):
            row["member_ref"] = member_ref
            row["member_count"] = len(members)
            dates = [str(member.get("invoice_date") or "").strip() for member in members]
            values = [member.get("invoice_value") for member in members]
            same_date = bool(dates) and all(dates) and len(set(dates)) == 1
            normalized_values = [str(value).strip() for value in values]
            same_value = bool(normalized_values) and all(normalized_values) and len(set(normalized_values)) == 1
            row["quick_select_modes"] = [
                mode for mode, matches in (
                    ("same_date", same_date),
                    ("same_invoice_value", same_value),
                    ("same_date_and_invoice_value", same_date and same_value),
                )
                if matches
            ]
            if not bool(row.get("blocked")):
                for mode in row["quick_select_modes"]:
                    predicate_counts[mode] = predicate_counts.get(mode, 0) + 1
        payload = _json_text(row)
        signature.update(payload.encode("utf-8"))
        signature.update(b"\n")
        row_buffer.append((phase_id, scope, position, row_key, payload))
        if isinstance(members, list):
            for member_position, member in enumerate(members):
                payload = _json_text(dict(member))
                signature.update(payload.encode("utf-8"))
                signature.update(b"\n")
                member_buffer.append((scope, member_ref, member_position, payload))
                if len(member_buffer) >= REVIEW_PAGE_LIMIT:
                    connection.executemany("INSERT INTO group_members VALUES (?, ?, ?, ?)", member_buffer)
                    member_buffer.clear()
        if len(row_buffer) >= REVIEW_PAGE_LIMIT:
            connection.executemany("INSERT INTO phase_rows VALUES (?, ?, ?, ?, ?)", row_buffer)
            row_buffer.clear()
        total += 1
        blocked += int(bool(row.get("blocked")))
    if row_buffer:
        connection.executemany("INSERT INTO phase_rows VALUES (?, ?, ?, ?, ?)", row_buffer)
    if member_buffer:
        connection.executemany("INSERT INTO group_members VALUES (?, ?, ?, ?)", member_buffer)
    manifest = {
        "phase_id": phase_id,
        "scope": scope,
        "kind": kind,
        "total_count": total,
        "selectable_count": total - blocked,
        "signature": signature.hexdigest(),
    }
    if predicate_counts:
        manifest["predicate_counts"] = predicate_counts
    return manifest


def _row_key(row: Mapping[str, Any], position: int) -> str:
    for key in ("group_key", "row_id", "source_row"):
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return str(position)


@contextmanager
def _open_valid(database_path: Path, *, now: float | None = None):
    path = Path(database_path)
    if not path.is_file():
        raise ReviewSessionExpiredError("This reconciliation review expired. Prepare it again.")
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        metadata = _metadata(connection)
        expires_at = float(metadata.get("expires_at_epoch") or 0.0)
        if expires_at <= float(time.time() if now is None else now):
            raise ReviewSessionExpiredError("This reconciliation review expired. Prepare it again.")
        yield connection
    finally:
        connection.close()


def _metadata(connection: sqlite3.Connection) -> dict[str, str]:
    return {str(key): str(value) for key, value in connection.execute("SELECT key, value FROM metadata")}


def _file_identity(raw: object) -> dict[str, Any]:
    path = Path(str(raw))
    try:
        stat = path.stat()
        return {"path": str(path.resolve()), "size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}
    except OSError:
        return {"path": str(path.resolve()), "missing": True}


def _content_identity(raw: object) -> dict[str, Any]:
    """Identify annual portal workbooks by content, not timestamp metadata."""
    path = Path(str(raw))
    try:
        digest = sha256()
        with path.open("rb") as source:
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
        return {"path": str(path.resolve()), "sha256": digest.hexdigest()}
    except OSError:
        return {"path": str(path.resolve()), "missing": True}


def _json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_json_default)


def _json_bytes(value: object) -> bytes:
    return _json_text(value).encode("utf-8")


def _json_default(value: object) -> object:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "item") and callable(getattr(value, "item")):
        return value.item()
    if hasattr(value, "isoformat") and callable(getattr(value, "isoformat")):
        return value.isoformat()
    return str(value)


__all__ = [
    "REVIEW_DATABASE_NAME", "REVIEW_PAGE_LIMIT", "REVIEW_SESSION_SECONDS",
    "ReviewSessionExpiredError", "ReviewSessionMismatchError",
    "materialize_review_payload", "read_group_members", "read_phase_page",
    "review_request_fingerprint", "validate_review_session",
]
