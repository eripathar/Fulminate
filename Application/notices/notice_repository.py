from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Literal, Protocol

from Application.notices.notice_view_status import get_notice_view_status


SCHEMA_VERSION = 3
NOTICE_LIST_PAGE_SIZE = 20
WORKFLOW_FIELDS = frozenset({
    "status_mode", "custom_status", "follow_up_type", "follow_up_custom_text",
    "follow_up_due_date", "assigned_to", "notes",
})
PORTAL_EDITABLE_FIELDS = frozenset({"notice_type", "description", "period", "issue_date", "due_date"})
EDITABLE_FIELDS = WORKFLOW_FIELDS | PORTAL_EDITABLE_FIELDS
_CLIENT_ID_RE = re.compile(r"^cl_[0-9a-f]{32}$")
_SPACE_RE = re.compile(r"\s+")
_NOT_APPLICABLE = {"na", "n/a", "not applicable"}


class NoticeRepositoryError(RuntimeError):
    pass


class NoticeNotFoundError(NoticeRepositoryError):
    pass


class NoticeRevisionError(NoticeRepositoryError):
    def __init__(self, message: str, *, current: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.current = current


class NoticeStoreBusyError(NoticeRepositoryError):
    pass


class NoticeStateVersionError(NoticeRepositoryError):
    pass


@dataclass(frozen=True)
class NoticeQuery:
    filter_name: str = "all"
    sort: str = "portal_order"
    direction: Literal["asc", "desc"] = "asc"


@dataclass(frozen=True)
class NoticeSelection:
    notice_keys: tuple[str, ...] = ()
    filter_name: str = ""

    def validate(self) -> None:
        if bool(self.notice_keys) == bool(self.filter_name):
            raise ValueError("Choose notice keys or one filter, but not both.")


class NoticeRepository(Protocol):
    def list_notices(self, client_id: str, query: NoticeQuery, cursor: str = "") -> dict[str, Any]: ...
    def get_notice(self, client_id: str, notice_key: str) -> dict[str, Any]: ...
    def get_case_details(self, client_id: str, notice_key: str) -> dict[str, Any]: ...
    def get_history(self, client_id: str, notice_key: str, cursor: str = "") -> dict[str, Any]: ...
    def apply_basic_scan(self, client_id: str, gstin: str, scan: dict[str, Any]) -> dict[str, Any]: ...
    def apply_detailed_capture(self, client_id: str, basic_revision: int, payload: dict[str, Any]) -> dict[str, Any]: ...
    def update_fields(self, client_id: str, notice_key: str, expected_revision: int, *, edited_by: str, updates: dict[str, Any]) -> dict[str, Any]: ...
    def set_view_status(self, client_id: str, selection: NoticeSelection, seen: bool) -> dict[str, Any]: ...
    def build_export(self, client_id: str, selection: NoticeSelection) -> list[dict[str, Any]]: ...


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_text(value: object) -> str:
    return _SPACE_RE.sub(" ", str(value or "")).strip()


def normalize_key(value: object) -> str:
    return normalize_text(value).casefold()


def validate_client_id(client_id: str) -> str:
    value = str(client_id or "").strip()
    if not _CLIENT_ID_RE.fullmatch(value):
        raise ValueError("A valid saved client is required.")
    return value


def notice_key(client_id: str, portal_notice_id: str) -> str:
    identity = normalize_key(portal_notice_id)
    if not identity:
        raise ValueError("A portal Notice/Order ID is required.")
    return hashlib.sha256(f"{validate_client_id(client_id)}\0{identity}".encode()).hexdigest()


def provisional_key(client_id: str, row: dict[str, Any]) -> str:
    payload = {key: row.get(key) for key in ("type", "description", "issued_date", "due_date", "actions")}
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(f"{validate_client_id(client_id)}\0provisional\0{encoded}".encode()).hexdigest()


def promote_provisional(state: dict[str, Any], client_id: str, row: dict[str, Any], stable_key: str) -> tuple[dict[str, Any] | None, bool]:
    fingerprint = provisional_key(client_id, row)
    matches = [
        (key, item) for key, item in state.get("notices", {}).items()
        if item.get("identity_kind") == "provisional" and item.get("currently_present", True)
        and key == fingerprint
    ]
    if len(matches) != 1:
        return state.get("notices", {}).get(stable_key), False
    old_key, previous = matches[0]
    state["notices"].pop(old_key, None)
    return previous, True


def normalize_date(value: object) -> str:
    text = normalize_text(value)
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    return ""


def normalize_due(value: object) -> tuple[dict[str, Any], str | None]:
    text = normalize_text(value)
    token = text.rstrip("*").strip().casefold()
    parsed = normalize_date(text)
    if parsed:
        return {"kind": "dated", "date": parsed}, None
    if token in _NOT_APPLICABLE:
        return {"kind": "not_applicable"}, None
    if not token or set(token) <= {"-", "—"}:
        return {"kind": "unclear"}, None
    return {"kind": "unclear"}, "unrecognized_due_date"


def validate_due(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("kind") not in {"dated", "not_applicable", "unclear"}:
        raise ValueError("Due value is not valid.")
    kind = str(value["kind"])
    parsed = normalize_date(value.get("date")) if kind == "dated" else ""
    if kind == "dated" and not parsed:
        raise ValueError("A valid due date is required when Due Date mode is Date.")
    return {"kind": kind, "date": parsed} if kind == "dated" else {"kind": kind}


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def normalized_portal_fields(row: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    due, due_issue = normalize_due(row.get("due_date"))
    issues = [due_issue] if due_issue else []
    fields = {
        "noticeOrderId": normalize_text(row.get("notice_id")),
        "type": normalize_text(row.get("type")),
        "descr": normalize_text(row.get("description")),
        "period": normalize_text(row.get("period")),
        "dtOfIssue": normalize_date(row.get("issued_date")),
        "dueDate": due,
        "dueDateRaw": normalize_text(row.get("due_date")),
        "extraFields": {normalize_text(k): normalize_text(v) for k, v in dict(row.get("extra_columns") or {}).items()},
    }
    if fields["type"] and fields["type"] == fields["descr"]:
        issues.append("type_description_equal")
    return fields, issues


def default_workflow_fields() -> dict[str, Any]:
    return {
        "status_mode": "auto_due", "custom_status": "", "follow_up_type": "none",
        "follow_up_custom_text": "", "follow_up_due_date": "", "assigned_to": "", "notes": "",
    }


def portal_editable_values(fields: dict[str, Any]) -> dict[str, str]:
    due = fields.get("dueDate") or {"kind": "unclear"}
    return {
        "notice_type": normalize_text(fields.get("type")),
        "description": normalize_text(fields.get("descr")),
        "period": normalize_text(fields.get("period")),
        "issue_date": normalize_date(fields.get("dtOfIssue")),
        "due_date": normalize_date(due.get("date")) if due.get("kind") == "dated" else "",
    }


def portal_value_is_meaningful(field: str, fields: dict[str, Any]) -> bool:
    if field == "due_date":
        return (fields.get("dueDate") or {}).get("kind") == "dated"
    return bool(portal_editable_values(fields)[field])


def effective_fields(notice: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    user = dict(notice.get("user") or {})
    portal = dict(notice.get("portal_fields") or {})
    portal_values = portal_editable_values(portal)
    overrides = dict(user.get("portal_overrides") or {})
    values = {**portal, **portal_values, **default_workflow_fields(), **dict(user.get("workflow_fields") or {}), **overrides}
    if values["due_date"]:
        values["dueDate"] = {"kind": "dated", "date": values["due_date"]}
    return values, {}


def ensure_stable_selection(notices: Iterable[dict[str, Any]]) -> None:
    if any(item.get("identity_kind") != "portal_id" for item in notices):
        raise ValueError("Actions require a stable portal Notice/Order ID.")


def due_days(due: Any, *, today: date | None = None) -> int | None:
    value = validate_due(due)
    if value["kind"] != "dated":
        return None
    return (date.fromisoformat(str(value["date"])) - (today or date.today())).days


def _notice_due_status(values: dict[str, Any], due: dict[str, Any], *, today: date | None = None) -> str | None:
    mode = str(values.get("status_mode") or "auto_due")
    labels = {
        "responded": "Responded",
        "drop_order_received": "Drop order rec'd",
        "demand_order_received": "Demand order rec'd",
        "just_fyi": "Just FYI",
    }
    if mode == "custom":
        return normalize_text(values.get("custom_status")) or None
    if mode != "auto_due":
        return labels.get(mode)
    if due.get("kind") == "not_applicable":
        return "Not Applicable"
    days = due_days(due, today=today)
    if days is None:
        return "Refer to notice document"
    if days < 0:
        return f"{abs(days)}d overdue"
    return "Due today" if days == 0 else f"{days}d left"


def _notice_follow_up(values: dict[str, Any]) -> str | None:
    follow_up_type = str(values.get("follow_up_type") or "")
    if not follow_up_type or follow_up_type == "none":
        return None
    if follow_up_type == "custom":
        return normalize_text(values.get("follow_up_custom_text")) or None
    return follow_up_type.replace("_", " ").title()


def project_notice_business(summary: dict[str, Any], *, today: date | None = None) -> dict[str, Any]:
    """Return the shared public business projection for one stored notice."""
    values = dict(summary.get("effective_fields") or {})
    due = dict(values.get("dueDate") or {"kind": "unclear"})
    due_on = normalize_text(values.get("due_date")) or None
    if due.get("kind") == "not_applicable":
        due_on = "not_applicable"
    follow_up_due_on = normalize_text(values.get("follow_up_due_date")) or None
    return {
        "notice_id": normalize_text(summary.get("portal_notice_id")) or None,
        "period": normalize_text(values.get("period")) or None,
        "type": normalize_text(values.get("notice_type")) or None,
        "description": normalize_text(values.get("description")) or None,
        "issued_on": normalize_text(values.get("issue_date")) or None,
        "due_on": due_on,
        "due_status": _notice_due_status(values, due, today=today),
        "status_mode": normalize_text(values.get("status_mode")) or "auto_due",
        "custom_status": normalize_text(values.get("custom_status")) or None,
        "notice_status": summary.get("view_status") if summary.get("view_status") in {"new", "updated", "seen"} else "new",
        "follow_up": _notice_follow_up(values),
        "follow_up_type": normalize_text(values.get("follow_up_type")) or "none",
        "follow_up_custom_text": normalize_text(values.get("follow_up_custom_text")) or None,
        "follow_up_due_on": follow_up_due_on,
        "days_left": due_days({"kind": "dated", "date": follow_up_due_on}, today=today) if follow_up_due_on else due_days(due, today=today),
        "assigned_to": normalize_text(values.get("assigned_to")) or None,
        "notes": normalize_text(values.get("notes")) or None,
    }


def upcoming_india_day() -> date:
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def project_upcoming_notice(
    notice: dict[str, Any], *, today: date, horizon: str | None,
) -> dict[str, Any] | None:
    """Fields shared by Upcoming reminders and the read-only saved notice."""
    values, _ = effective_fields(notice)
    effective_due = values.get("dueDate") or {"kind": "unclear"}
    due_on = _upcoming_date(values["due_date"]) if effective_due.get("kind") == "dated" else None
    mode = normalize_text(values["status_mode"]) or "auto_due"
    response_on = due_on if mode in {"auto_due", "custom"} else None
    follow_up_type = normalize_text(values["follow_up_type"]) or "none"
    follow_up_on = _upcoming_date(values["follow_up_due_date"]) if follow_up_type != "none" else None
    view_status = get_notice_view_status(notice)
    if horizon is not None and view_status == "seen" and not any(
        day and day <= horizon for day in (response_on, follow_up_on)
    ):
        return None
    follow_up = {"appeal": "Appeal", "payment": "Payment", "hearing": "Hearing"}.get(follow_up_type, "Follow-up")
    status = "Custom status" if mode == "custom" else _notice_due_status(values, effective_due, today=today)
    result = {
        "notice_key": notice.get("notice_key", ""),
        "notice_type": normalize_text(values["notice_type"]) or None,
        "issued_on": _upcoming_date(values["issue_date"]),
        "status": status,
        "view_status": view_status,
        "due_on": due_on,
        "response_reminder_on": response_on,
        "follow_up": follow_up if follow_up_type != "none" else None,
        "follow_up_on": follow_up_on,
    }
    if horizon is not None:
        result["assigned_to"] = normalize_text(values["assigned_to"]) or None
        result["editable"] = notice.get("identity_kind") == "portal_id"
    return result


def _upcoming_date(value: Any) -> str | None:
    value = normalize_text(value)
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return value if parsed.isoformat() == value else None


def matches_filter(summary: dict[str, Any], filter_name: str) -> bool:
    if filter_name in {"", "all"}:
        return True
    effective = summary.get("effective_fields") or {}
    due = effective.get("dueDate") or {"kind": "unclear"}
    if filter_name == "not_applicable":
        return due.get("kind") == "not_applicable"
    if filter_name == "due_unclear":
        return due.get("kind") == "unclear"
    if filter_name == "responded":
        return effective.get("status_mode") == "responded"
    if filter_name == "dropped":
        return effective.get("status_mode") == "drop_order_received"
    days = due_days(due)
    if effective.get("status_mode") != "auto_due" or days is None:
        return False
    if filter_name == "overdue":
        return days < 0
    if filter_name == "due_3":
        return 0 <= days <= 3
    if filter_name == "due_7":
        return 0 <= days <= 7
    return False
