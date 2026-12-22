from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal, Protocol

from Application.notices.notice_json_repository import _client_lock, _os_lock
from Application.notices.notice_repository import NOTICE_LIST_PAGE_SIZE, NoticeRevisionError, normalize_date, normalize_key, normalize_text, validate_client_id
from Application.notices.pagination import paginate_stored_records

ApplicationType = Literal["appeal", "drc03", "refund"]
APPLICATION_TYPES: tuple[ApplicationType, ...] = ("appeal", "drc03", "refund")
_PORTAL_FIELDS = ("form_no", "description", "filing_date", "portal_status")
_REFUND_PORTAL_FIELDS = ("gstin", "arn", "arn_date", "category", "tax_period", "jurisdiction_information", "refund_amount_claimed", "action_status")
_LOCAL_FIELDS = ("period", "due_date", "workflow_status", "follow_up", "assigned_to", "notes")


class ApplicationRepository(Protocol):
    def list_rows(self, client_id: str, app_type: ApplicationType, *, filter_name: str = "all", search: str = "", cursor: str = "") -> dict[str, Any]: ...
    def apply_month_scan(self, client_id: str, gstin: str, app_type: ApplicationType, month: str, scan: dict[str, Any]) -> dict[str, Any]: ...
    def apply_range_scan(self, client_id: str, gstin: str, app_type: ApplicationType, start: date, end: date, scan: dict[str, Any]) -> dict[str, Any]: ...
    def update_fields(self, client_id: str, app_type: ApplicationType, arn_rfn: str, expected_revision: int, *, edited_by: str, updates: dict[str, str]) -> dict[str, Any]: ...
    def set_read(self, client_id: str, app_type: ApplicationType, arn_rfns: list[str], read: bool) -> dict[str, Any]: ...
    def history(self, client_id: str, app_type: ApplicationType, arn_rfn: str) -> list[dict[str, Any]]: ...


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _month_key(value: str) -> str:
    try:
        return datetime.strptime(str(value), "%Y-%m").strftime("%Y-%m")
    except ValueError as exc:
        raise ValueError("A valid YYYY-MM month is required.") from exc


def _default_local(month: str) -> dict[str, str]:
    return {"period": month, "due_date": "", "workflow_status": "", "follow_up": "", "assigned_to": "", "notes": ""}


def _filter(row: dict[str, Any], name: str, search: str) -> bool:
    portal = row.get("portal", {})
    status = normalize_key(portal.get("portal_status") or portal.get("action_status"))
    tokens = {
        "submitted": "submitted" in status,
        "admitted": "admitted" in status,
        "order_passed": "order passed" in status,
        "filed": "filed" in status,
        "disbursed": "disbursed" in status,
    }
    if name not in {"", "all"} and not tokens.get(name, False):
        return False
    needle = normalize_key(search)
    if not needle:
        return True
    text = " ".join(str(value) for value in [row.get("arn_rfn", ""), *portal.values(), *(row.get("local", {}) or {}).values()])
    return needle in normalize_key(text)


class JsonApplicationRepository:
    """Client-local JSON implementation; the protocol keeps future DB stores swappable."""

    def __init__(self, path_resolver: Callable[[str, ApplicationType], Path], lock_root: Path) -> None:
        self._path_resolver = path_resolver
        self._lock_root = Path(lock_root)

    def _path(self, client_id: str, app_type: ApplicationType) -> Path:
        return Path(self._path_resolver(validate_client_id(client_id), app_type))

    def _empty(self, client_id: str, app_type: ApplicationType) -> dict[str, Any]:
        return {"schema_version": 1, "client": {"client_id": client_id, "gstin": ""}, "application_type": app_type, "store_revision": 0, "rows": {}, "months": {}}

    def _load(self, client_id: str, app_type: ApplicationType) -> dict[str, Any]:
        path = self._path(client_id, app_type)
        if not path.exists():
            return self._empty(client_id, app_type)
        try:
            state = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            raise ValueError("Appeal status data could not be read safely.") from exc
        if not isinstance(state, dict) or state.get("schema_version") != 1 or state.get("application_type") != app_type or (state.get("client") or {}).get("client_id") != client_id:
            raise ValueError("Appeal status data needs an application update.")
        if not isinstance(state.get("rows"), dict) or not isinstance(state.get("months"), dict):
            raise ValueError("Appeal status data is malformed.")
        return state

    def _write(self, client_id: str, app_type: ApplicationType, state: dict[str, Any]) -> None:
        path = self._path(client_id, app_type)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    @contextmanager
    def _mutation(self, client_id: str, app_type: ApplicationType) -> Iterator[dict[str, Any]]:
        validated = validate_client_id(client_id)
        with _client_lock(f"appeal:{validated}:{app_type}"), _os_lock(self._lock_root / f"{validated}-{app_type}.lock"):
            state = self._load(validated, app_type)
            yield state
            state["store_revision"] = int(state.get("store_revision", 0)) + 1
            self._write(validated, app_type, state)

    @staticmethod
    def _summary(row: dict[str, Any]) -> dict[str, Any]:
        return {"arn_rfn": row["arn_rfn"], "portal": copy.deepcopy(row.get("portal", {})), "local": copy.deepcopy(row.get("local", {})), "months": list(row.get("months", [])), "read_at": row.get("read_at"), "edit_revision": int(row.get("edit_revision", 0)), "currently_present": bool(row.get("currently_present", True)), "history": copy.deepcopy(row.get("history", []))}

    def list_rows(
        self,
        client_id: str,
        app_type: ApplicationType,
        *,
        filter_name: str = "all",
        search: str = "",
        cursor: str = "",
    ) -> dict[str, Any]:
        state = self._load(client_id, app_type)
        rows = [self._summary(item) for item in state["rows"].values() if item.get("currently_present", True) and _filter(item, filter_name, search)]
        rows.sort(key=lambda item: (item["portal"].get("filing_date", ""), item["arn_rfn"]), reverse=True)
        counts = {key: sum(1 for item in state["rows"].values() if item.get("currently_present", True) and _filter(item, key, "")) for key in ("all", "submitted", "admitted", "order_passed")}
        page, next_cursor = paginate_stored_records(
            rows,
            cursor=cursor,
            client_id=client_id,
            record_type=app_type,
            revision=int(state["store_revision"]),
            query=(filter_name, search),
            invalid_cursor_message=f"{app_type.upper()} list cursor is not valid.",
            revision_error=lambda: NoticeRevisionError(
                f"{app_type.upper()} list changed; reload the first page."
            ),
            page_size=NOTICE_LIST_PAGE_SIZE,
        )
        return {
            "store_revision": state["store_revision"],
            "rows": page,
            "counts": counts,
            "months": copy.deepcopy(state["months"]),
            "next_cursor": next_cursor,
            "total_count": len(rows),
        }

    def apply_refund_scan(self, client_id: str, gstin: str, filing_year: str, scan: dict[str, Any]) -> dict[str, Any]:
        """Persist only the eight visible refund-status columns; raw portal data is not stored."""
        if not scan.get("succeeded") or not re.fullmatch(r"\d{4}-\d{2}", filing_year):
            raise ValueError("A complete refund-status scan and valid filing year are required.")
        raw_rows = list(scan.get("rows") or [])
        seen: set[str] = set()
        for raw in raw_rows:
            identity = normalize_key(raw.get("arn"))
            if not identity or identity in seen:
                raise ValueError("The portal returned a missing or conflicting ARN; this filing year was not saved.")
            seen.add(identity)
        checked_at = str(scan.get("checked_at") or _now())
        with self._mutation(client_id, "refund") as state:
            state["client"] = {"client_id": client_id, "gstin": normalize_text(gstin).upper()}
            state.setdefault("years", {})[filing_year] = {"scan_status": "succeeded", "checked_at": checked_at, "rows": len(raw_rows), "pages_scanned": int(scan.get("pages_scanned", 0))}
            for raw in raw_rows:
                portal = {field: normalize_text(raw.get(field)) for field in _REFUND_PORTAL_FIELDS}
                key, previous = normalize_key(portal["arn"]), state["rows"].get(normalize_key(portal["arn"]))
                history = copy.deepcopy((previous or {}).get("history", []))
                for field in _REFUND_PORTAL_FIELDS:
                    old, new = ((previous or {}).get("portal", {}).get(field, ""), portal[field])
                    if previous and old != new:
                        history.append({"at": checked_at, "edited_by": "Portal sync", "field_name": field, "action": "portal_sync", "old_value": old, "new_value": new})
                state["rows"][key] = {**copy.deepcopy(previous or {}), "arn_rfn": portal["arn"], "portal": portal, "local": {}, "read_at": (previous or {}).get("read_at"), "edit_revision": int((previous or {}).get("edit_revision", 0)), "history": history, "months": sorted(set((previous or {}).get("months", [])) | {filing_year}), "currently_present": True, "last_seen_at": checked_at}
        return self.list_rows(client_id, "refund")

    def apply_month_scan(self, client_id: str, gstin: str, app_type: ApplicationType, month: str, scan: dict[str, Any]) -> dict[str, Any]:
        month = _month_key(month)
        if not scan.get("succeeded"):
            raise ValueError("Only a fully successful application scan may be saved.")
        raw_rows = list(scan.get("rows") or [])
        seen: set[str] = set()
        for raw in raw_rows:
            identity = normalize_key(raw.get("arn_rfn"))
            if not identity or identity in seen:
                raise ValueError("The portal returned a missing or conflicting ARN/RFN; this month was not saved.")
            seen.add(identity)
        now = str(scan.get("checked_at") or _now())
        with self._mutation(client_id, app_type) as state:
            state["client"] = {"client_id": client_id, "gstin": normalize_text(gstin).upper()}
            rows = state["rows"]
            for key, existing in rows.items():
                if month in set(existing.get("months", [])) and key not in seen and existing.get("currently_present", True):
                    existing["currently_present"] = False
                    existing.setdefault("history", []).append({"at": now, "edited_by": "Portal sync", "field_name": "presence", "action": "absent_from_latest_portal_scan", "old_value": "present", "new_value": "absent"})
            for raw in raw_rows:
                key = normalize_key(raw["arn_rfn"])
                portal = {"form_no": normalize_text(raw.get("form_no")), "description": normalize_text(raw.get("description")), "filing_date": normalize_date(raw.get("filing_date")), "portal_status": normalize_text(raw.get("portal_status"))}
                previous = rows.get(key)
                history = copy.deepcopy((previous or {}).get("history", []))
                if previous:
                    for field in _PORTAL_FIELDS:
                        old, new = (previous.get("portal") or {}).get(field, ""), portal[field]
                        if old != new:
                            history.append({"at": now, "edited_by": "Portal sync", "field_name": field, "action": "portal_sync", "old_value": old, "new_value": new})
                rows[key] = {**copy.deepcopy(previous or {}), "arn_rfn": normalize_text(raw["arn_rfn"]), "portal": portal, "local": copy.deepcopy((previous or {}).get("local") or _default_local(month)), "read_at": (previous or {}).get("read_at"), "edit_revision": int((previous or {}).get("edit_revision", 0)), "history": history, "months": sorted(set((previous or {}).get("months", [])) | {month}), "currently_present": True, "last_seen_at": now}
            today_month = date.today().strftime("%Y-%m")
            state["months"][month] = {"scan_status": "succeeded", "coverage": "partial" if month == today_month else "complete", "checked_at": now, "rows": len(raw_rows), "pages_scanned": int(scan.get("pages_scanned", 0))}
        return self.list_rows(client_id, app_type)

    def apply_range_scan(self, client_id: str, gstin: str, app_type: ApplicationType, start: date, end: date, scan: dict[str, Any]) -> dict[str, Any]:
        """Merge one portal range scan without marking prior month rows absent.

        An ongoing scheduled range is not a complete replacement scan for any
        single month, so existing application workflow records remain present
        unless a full month scan establishes otherwise.
        """
        if start > end:
            raise ValueError("The application range start cannot be after its end.")
        if not scan.get("succeeded"):
            raise ValueError("Only a fully successful application scan may be saved.")
        raw_rows = list(scan.get("rows") or [])
        seen: set[str] = set()
        for raw in raw_rows:
            identity = normalize_key(raw.get("arn_rfn"))
            if not identity or identity in seen:
                raise ValueError("The portal returned a missing or conflicting ARN/RFN; this range was not saved.")
            seen.add(identity)
        checked_at = str(scan.get("checked_at") or _now())
        start_month = start.strftime("%Y-%m")
        with self._mutation(client_id, app_type) as state:
            state["client"] = {"client_id": client_id, "gstin": normalize_text(gstin).upper()}
            rows = state["rows"]
            for raw in raw_rows:
                key = normalize_key(raw["arn_rfn"])
                portal = {"form_no": normalize_text(raw.get("form_no")), "description": normalize_text(raw.get("description")), "filing_date": normalize_date(raw.get("filing_date")), "portal_status": normalize_text(raw.get("portal_status"))}
                previous = rows.get(key)
                history = list((previous or {}).get("history") or [])
                if previous:
                    for field in _PORTAL_FIELDS:
                        old, new = (previous.get("portal") or {}).get(field, ""), portal[field]
                        if old != new:
                            history.append({"at": checked_at, "edited_by": "Portal sync", "field_name": field, "action": "portal_sync", "old_value": old, "new_value": new})
                rows[key] = {**copy.deepcopy(previous or {}), "arn_rfn": normalize_text(raw["arn_rfn"]), "portal": portal, "local": copy.deepcopy((previous or {}).get("local") or _default_local(start_month)), "read_at": (previous or {}).get("read_at"), "edit_revision": int((previous or {}).get("edit_revision", 0)), "history": history, "months": sorted(set((previous or {}).get("months", [])) | {start_month}), "currently_present": True, "last_seen_at": checked_at}
            state["months"][start_month] = {"scan_status": "succeeded", "coverage": "partial", "checked_at": checked_at, "rows": len(raw_rows), "pages_scanned": int(scan.get("pages_scanned", 0)), "range_start": start.isoformat(), "range_end": end.isoformat()}
        return self.list_rows(client_id, app_type)

    def update_fields(self, client_id: str, app_type: ApplicationType, arn_rfn: str, expected_revision: int, *, edited_by: str, updates: dict[str, str]) -> dict[str, Any]:
        if set(updates) - set(_LOCAL_FIELDS):
            raise ValueError("Only local appeal workflow fields can be edited.")
        key = normalize_key(arn_rfn)
        with self._mutation(client_id, app_type) as state:
            row = state["rows"].get(key)
            if not row:
                raise ValueError("Application was not found.")
            if int(row.get("edit_revision", 0)) != expected_revision:
                raise NoticeRevisionError("Application changed after it was opened.", current=self._summary(row))
            local = row.setdefault("local", _default_local(""))
            for field, value in updates.items():
                new = normalize_date(value) if field == "due_date" else normalize_text(value)
                if local.get(field, "") != new:
                    row.setdefault("history", []).append({"at": _now(), "edited_by": normalize_text(edited_by) or "User", "field_name": field, "action": "workflow_updated", "old_value": local.get(field, ""), "new_value": new})
                    local[field] = new
            row["edit_revision"] = int(row.get("edit_revision", 0)) + 1
            return self._summary(row)

    def set_read(self, client_id: str, app_type: ApplicationType, arn_rfns: list[str], read: bool) -> dict[str, Any]:
        keys = {normalize_key(value) for value in arn_rfns}
        with self._mutation(client_id, app_type) as state:
            changed = []
            for key in keys:
                if row := state["rows"].get(key):
                    row["read_at"] = _now() if read else None
                    changed.append(self._summary(row))
            return {"rows": changed}

    def history(self, client_id: str, app_type: ApplicationType, arn_rfn: str) -> list[dict[str, Any]]:
        row = self._load(client_id, app_type)["rows"].get(normalize_key(arn_rfn))
        if not row:
            raise ValueError("Application was not found.")
        return list(reversed(copy.deepcopy(row.get("history", []))))
