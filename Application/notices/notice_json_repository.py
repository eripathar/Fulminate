from __future__ import annotations
import copy, json, os, tempfile, threading, time, weakref
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator
from Application.notices.notice_case_ids import case_notice_ids
from Application.notices.notice_view_status import advance_notice_version, get_notice_view_status, initialize_notice_view_status, migrate_notice_view_status
from Application.notices.notice_repository import (
    EDITABLE_FIELDS,
    NOTICE_LIST_PAGE_SIZE, PORTAL_EDITABLE_FIELDS,
    SCHEMA_VERSION,
    NoticeNotFoundError,
    NoticeQuery,
    NoticeRevisionError,
    NoticeSelection,
    NoticeStateVersionError,
    NoticeStoreBusyError,
    canonical_json,
    default_workflow_fields,
    effective_fields, ensure_stable_selection,
    matches_filter,
    normalize_date,
    normalize_key,
    normalize_text,
    notice_key, portal_editable_values, portal_value_is_meaningful, normalized_portal_fields,
    provisional_key, promote_provisional,
    utc_now,
    validate_client_id,
)
from Application.notices.pagination import paginate_stored_records
LOCK_TIMEOUT_SECONDS = 5.0; MAX_SOURCE_VARIANTS = 5
_LOCKS_GUARD = threading.Lock()
_LOCKS: weakref.WeakValueDictionary[str, threading.Lock] = weakref.WeakValueDictionary()
def _client_lock(client_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(client_id)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[client_id] = lock
        return lock
@contextmanager
def _os_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+b")
    stream.seek(0, os.SEEK_END)
    if stream.tell() == 0:
        stream.write(b"0")
        stream.flush()
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    while True:
        try:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError as exc:
            if time.monotonic() >= deadline:
                stream.close()
                raise NoticeStoreBusyError("Notice state is busy; try again.") from exc
            time.sleep(0.05)
    try:
        yield
    finally:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        stream.close()
class JsonNoticeRepository:
    def __init__(self, root: Path) -> None:
        self.root = Path(root); self._cache: dict[str, tuple[int, int, int, dict[str, Any]]] = {}
    def path_for(self, client_id: str) -> Path:
        return self.root / f"{validate_client_id(client_id)}.json"
    def _empty(self, client_id: str, gstin: str = "") -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "client": {"client_id": client_id, "gstin": normalize_text(gstin).upper()},
            "store_revision": 0,
            "discovery_revision": 0,
            "scan_state": {"last_checked_at": "", "last_scan_status": "", "pages_scanned": 0, "portal_page_limit_reached": False, "rows_scanned": 0, "unique_notice_ids": 0, "conflicts": 0, "issue_codes": []},
            "notices": {}, "cases": {},
        }
    def _validate(self, client_id: str, state: Any) -> dict[str, Any]:
        if not isinstance(state, dict) or int(state.get("schema_version") or 0) not in {2, SCHEMA_VERSION}:
            raise NoticeStateVersionError("Notices data needs an application update.")
        if (state.get("client") or {}).get("client_id") != client_id:
            raise NoticeStateVersionError("Notice state belongs to a different saved client.")
        if not isinstance(state.get("notices"), dict) or not isinstance(state.get("cases"), dict):
            raise NoticeStateVersionError("Notice state is malformed.")
        return state
    @staticmethod
    def _migrate_view_status(state: dict[str, Any]) -> bool:
        if int(state.get("schema_version", 0)) != 2:
            return False
        for notice in state["notices"].values():
            migrate_notice_view_status(notice)
        state["schema_version"] = SCHEMA_VERSION
        return True
    def _load(self, client_id: str, *, fresh: bool = False) -> dict[str, Any]:
        path = self.path_for(client_id)
        if not path.exists():
            return self._empty(client_id)
        stat = path.stat()
        cached = self._cache.get(client_id)
        if not fresh and cached and cached[:3] == (stat.st_mtime_ns, stat.st_size, SCHEMA_VERSION):
            return copy.deepcopy(cached[3])
        try:
            state = self._validate(client_id, json.loads(path.read_text(encoding="utf-8-sig")))
            if self._migrate_view_status(state):
                self._write(client_id, state)
        except NoticeStateVersionError:
            raise
        except Exception as exc:
            raise NoticeStateVersionError("Notice state could not be read safely.") from exc
        self._cache[client_id] = (stat.st_mtime_ns, stat.st_size, SCHEMA_VERSION, copy.deepcopy(state))
        return state
    def _write(self, client_id: str, state: dict[str, Any], *, path: Path | None = None, before_replace: Callable[[], None] | None = None) -> None:
        path = self.path_for(client_id) if path is None else path
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if before_replace is not None:
                before_replace()
            os.replace(temporary, path)
            self._cache.pop(client_id, None)
        finally:
            Path(temporary).unlink(missing_ok=True)
    @contextmanager
    def _mutation(self, client_id: str) -> Iterator[dict[str, Any]]:
        validate_client_id(client_id)
        with _client_lock(client_id), _os_lock(self.path_for(client_id).with_suffix(".lock")):
            state = self._load(client_id, fresh=True)
            yield state
            state["store_revision"] = int(state.get("store_revision", 0)) + 1
            self._write(client_id, state)
    @staticmethod
    def _summary(notice: dict[str, Any]) -> dict[str, Any]:
        effective, portal_changes = effective_fields(notice)
        summary = {
            "notice_key": notice.get("notice_key", ""), "portal_notice_id": notice.get("portal_notice_id", ""),
            "portal_position": int(notice.get("portal_position", 0)),
            "identity_kind": notice.get("identity_kind", "portal_id"), "currently_present": bool(notice.get("currently_present", True)),
            "case_id": notice.get("case_id"), "portal_fields": copy.deepcopy(notice.get("portal_fields") or {}),
            "effective_fields": effective, "portal_changes": portal_changes,
            "notice_version": int(notice.get("notice_version", 1)), "seen_version": notice.get("seen_version"),
            "seen_at": notice.get("seen_at"), "view_status": get_notice_view_status(notice),
            "edit_revision": int((notice.get("user") or {}).get("edit_revision", 0)),
            "details_status": notice.get("details_status", "summary_only"), "capture_status": notice.get("capture_status", "summary_only"),
            "capture_warnings": list(notice.get("capture_warnings") or ()), "identity_conflict": bool(notice.get("identity_conflict")),
        }
        from Application.notices.notice_repository import project_notice_business
        summary["business_fields"] = project_notice_business(summary)
        return summary
    @staticmethod
    def _counts(summaries: list[dict[str, Any]]) -> dict[str, int]:
        names = ("all", "overdue", "due_3", "due_7", "responded", "dropped", "not_applicable", "due_unclear")
        counts = {name: sum(1 for item in summaries if matches_filter(item, name)) for name in names}
        counts.update({name: sum(1 for item in summaries if item.get("view_status") == name) for name in ("new", "updated", "seen")})
        return counts
    def list_notices(self, client_id: str, query: NoticeQuery, cursor: str = "") -> dict[str, Any]:
        state = self._load(client_id)
        summaries = [self._summary(item) for item in state["notices"].values() if item.get("currently_present", True)]
        summaries = [item for item in summaries if matches_filter(item, query.filter_name)]
        reverse = query.direction == "desc"
        def sort_value(item: dict[str, Any]):
            if query.sort == "portal_order": return (0, int(item.get("portal_position", 0)))
            if query.sort == "portal_notice_id": return (0, normalize_key(item.get("portal_notice_id")))
            value = (item.get("effective_fields") or {}).get(query.sort)
            if query.sort in {"dtOfIssue", "dueDate"}:
                if query.sort == "dueDate":
                    kind, value = (value or {}).get("kind", "unclear"), (value or {}).get("date") or ""
                    dated = int(value.replace("-", "")) if value else 0; return ({"dated": 0, "not_applicable": 1, "unclear": 2}.get(kind, 2), -dated if reverse else dated)
                return (0 if value else 1, value or "")
            return (0, normalize_key(value))
        summaries.sort(key=lambda item: (sort_value(item), item["notice_key"]), reverse=reverse and query.sort != "dueDate")
        page, next_cursor = paginate_stored_records(
            summaries,
            cursor=cursor,
            client_id=client_id,
            record_type="notice",
            revision=int(state["store_revision"]),
            query=(query.filter_name, query.sort, query.direction),
            invalid_cursor_message="Notice list cursor is not valid.",
            revision_error=lambda: NoticeRevisionError("Notice list changed; reload the first page."),
            page_size=NOTICE_LIST_PAGE_SIZE,
        )
        all_summaries = [self._summary(item) for item in state["notices"].values() if item.get("currently_present", True)]
        return {"store_revision": state["store_revision"], "discovery_revision": state["discovery_revision"], "notices": page, "aggregate_counts": self._counts(all_summaries), "next_cursor": next_cursor, "total_count": len(summaries), "scan_state": copy.deepcopy(state["scan_state"])}
    def get_notice(self, client_id: str, key: str) -> dict[str, Any]:
        notice = self._load(client_id)["notices"].get(key)
        if not notice:
            raise NoticeNotFoundError("Notice was not found.")
        return self._summary(notice)
    def get_case_details(self, client_id: str, key: str) -> dict[str, Any]:
        state = self._load(client_id)
        notice = state["notices"].get(key)
        if not notice:
            raise NoticeNotFoundError("Notice was not found.")
        case_id = notice.get("case_id")
        case = copy.deepcopy(state["cases"].get(case_id)) if case_id else None
        siblings = [{"notice_key": item["notice_key"], "noticeOrderId": item["portal_notice_id"]} for item in state["notices"].values() if case_id and item.get("case_id") == case_id and item.get("currently_present", True)]
        return {"notice_key": key, "case": case, "linked_notices": siblings}
    def get_history(self, client_id: str, key: str, cursor: str = "") -> dict[str, Any]:
        state = self._load(client_id)
        notice = state["notices"].get(key)
        if not notice:
            raise NoticeNotFoundError("Notice was not found.")
        history = list(reversed((notice.get("user") or {}).get("history") or []))
        offset = int(cursor or 0)
        page = history[offset:offset + NOTICE_LIST_PAGE_SIZE]
        return {"history": copy.deepcopy(page), "next_cursor": str(offset + len(page)) if offset + len(page) < len(history) else ""}
    def apply_basic_scan(self, client_id: str, gstin: str, scan: dict[str, Any]) -> dict[str, Any]:
        now, rows = str(scan.get("checked_at") or utc_now()), list(scan.get("rows") or ())
        groups: dict[str, list[dict[str, Any]]] = {}
        for raw in rows:
            row = dict(raw)
            identity = normalize_key(row.get("notice_id")) or f"provisional:{provisional_key(client_id, row)}"
            variants = list(row.pop("source_variants", []) or [])
            groups.setdefault(identity, []).extend([row, *(dict(item) for item in variants if isinstance(item, dict))])
        with self._mutation(client_id) as state:
            state["client"] = {"client_id": client_id, "gstin": normalize_text(gstin).upper()}
            notices = state["notices"]
            seen: set[str] = set(); new_count = updated_count = unchanged_count = 0
            issues = set(scan.get("issue_codes") or ())
            for position, (identity, variants) in enumerate(groups.items()):
                variants = sorted(variants, key=canonical_json)
                portal_id = normalize_text(variants[0].get("notice_id"))
                key = notice_key(client_id, portal_id) if portal_id else identity.split(":", 1)[1]
                fields_by_variant = [normalized_portal_fields(item) for item in variants]
                variant_issues = {issue for _, found in fields_by_variant for issue in found}
                previous, promoted = promote_provisional(state, client_id, variants[0], key) if portal_id else (notices.get(key), False); issues.update(("identity_promoted",) if promoted else ())
                fields: dict[str, Any] = {}
                conflict = False
                for field in fields_by_variant[0][0]:
                    values = [item[0].get(field) for item in fields_by_variant]
                    nonempty = [value for value in values if value not in ("", None, {}, [])]
                    if nonempty and all(canonical_json(value) == canonical_json(nonempty[0]) for value in nonempty):
                        fields[field] = nonempty[0]
                    elif nonempty:
                        conflict = True
                        fields[field] = (previous or {}).get("portal_fields", {}).get(field, {"kind": "unclear"} if field == "dueDate" else "")
                    else:
                        fields[field] = {"kind": "unclear"} if field == "dueDate" else ""
                fingerprint = canonical_json(fields)
                old_fingerprint = (previous or {}).get("portal_fingerprint", "")
                if not previous: new_count += 1
                elif fingerprint != old_fingerprint: updated_count += 1
                else: unchanged_count += 1
                user = copy.deepcopy((previous or {}).get("user") or {"edit_revision": 0, "workflow_fields": default_workflow_fields(), "portal_overrides": {}, "history": []})
                portal_sync_changed = False
                if previous and fingerprint != old_fingerprint:
                    previous_effective = effective_fields(previous)[0]
                    previous_portal = dict(previous.get("portal_fields") or {})
                    overrides = user.setdefault("portal_overrides", {})
                    for field in PORTAL_EDITABLE_FIELDS:
                        old_value, new_value = portal_editable_values(previous_portal)[field], portal_editable_values(fields)[field]
                        if portal_value_is_meaningful(field, fields) and old_value != new_value:
                            visible_old = previous_effective[field]
                            overrides.pop(field, None)
                            user.setdefault("history", []).append({"at": now, "edited_by": "Portal sync", "field_name": field, "action": "portal_sync", "old_value": visible_old, "new_value": new_value})
                            portal_sync_changed = True
                    old_due_raw, new_due_raw = normalize_text(previous_portal.get("dueDateRaw")), normalize_text(fields.get("dueDateRaw"))
                    if old_due_raw != new_due_raw and not portal_value_is_meaningful("due_date", fields) and previous_effective["due_date"]:
                        overrides["due_date"] = previous_effective["due_date"]
                        user.setdefault("history", []).append({"at": now, "edited_by": "Portal sync", "field_name": "due_date", "action": "portal_sync", "old_value": previous_effective["due_date"], "new_value": new_due_raw})
                        portal_sync_changed = True
                if portal_sync_changed:
                    user["edit_revision"] = int(user.get("edit_revision", 0)) + 1
                view_state = copy.deepcopy(previous or {})
                if not previous:
                    initialize_notice_view_status(view_state, seen=False)
                elif fingerprint != old_fingerprint:
                    advance_notice_version(view_state)
                notices[key] = {
                    **copy.deepcopy(previous or {}), "notice_key": key, "portal_notice_id": portal_id,
                    "portal_position": position,
                    "identity_kind": "portal_id" if portal_id else "provisional", "currently_present": True,
                    "portal_fields": fields, "portal_fingerprint": fingerprint, "case_id": (previous or {}).get("case_id"),
                    "details_status": (previous or {}).get("details_status", "summary_only"), "capture_status": (previous or {}).get("capture_status", "summary_only"),
                    "capture_warnings": list((previous or {}).get("capture_warnings") or ()), "user": user,
                    "notice_version": view_state["notice_version"], "seen_version": view_state["seen_version"], "seen_at": view_state["seen_at"],
                    "source_variants": variants[:MAX_SOURCE_VARIANTS] if len(variants) > 1 else [], "identity_conflict": conflict,
                }
                seen.add(key)
                issues.update(variant_issues)
                if conflict:
                    issues.add("identity_conflict")
            if scan.get("status") == "complete":
                for key, item in notices.items():
                    if key not in seen:
                        item["currently_present"] = False
            state["discovery_revision"] = int(state.get("discovery_revision", 0)) + 1
            state["scan_state"] = {"last_checked_at": now, "last_scan_status": "partial" if "identity_conflict" in issues and scan.get("status") == "complete" else scan.get("status", "complete"), "pages_scanned": int(scan.get("pages_scanned", 0)), "portal_page_limit_reached": bool(scan.get("portal_page_limit_reached")), "rows_scanned": len(rows), "unique_notice_ids": len(groups), "conflicts": sum(bool(item.get("identity_conflict")) for item in notices.values()), "issue_codes": sorted(issues)}
            revision = state["discovery_revision"]
        return {"discovery_revision": revision, "rows": len(rows), "unique_notices": len(groups), "new_count": new_count, "updated_count": updated_count, "unchanged_count": unchanged_count, "issue_codes": sorted(issues)}
    def apply_detailed_capture(self, client_id: str, basic_revision: int, payload: dict[str, Any]) -> dict[str, Any]:
        with self._mutation(client_id) as state:
            if int(state.get("discovery_revision", 0)) != int(basic_revision):
                raise NoticeRevisionError("Notice discovery changed before details could be committed.")
            updated = 0; advanced_keys: set[str] = set()
            for case in payload.get("cases") or ():
                if not isinstance(case, dict):
                    continue
                case_id = normalize_text(case.get("case_id"))
                if not case_id:
                    continue
                fingerprint = canonical_json({k: v for k, v in case.items() if k not in {"last_seen_at", "last_capture_attempt_at", "last_capture_success_at", "detail_fingerprint"}})
                previous = state["cases"].get(case_id)
                captured = case.get("capture_status") in {"captured", "captured_with_warnings"}
                changed = captured and (previous is None or previous.get("detail_fingerprint") != fingerprint)
                stored = copy.deepcopy(case) if captured or previous is None else copy.deepcopy(previous)
                stored["detail_fingerprint"] = fingerprint if captured or previous is None else previous.get("detail_fingerprint")
                if previous and not captured:
                    stored["last_capture_attempt_at"] = case.get("last_capture_attempt_at") or utc_now()
                    stored["capture_warnings"] = list(case.get("capture_warnings") or ("case_capture_failed",))
                state["cases"][case_id] = stored
                linked_ids = case_notice_ids(case)
                stored["notice_ids"] = linked_ids
                for linked_id in linked_ids:
                    key = notice_key(client_id, linked_id)
                    notice = state["notices"].get(key)
                    if not notice or notice.get("identity_conflict"):
                        continue
                    notice["case_id"] = case_id
                    has_detail = bool(case.get("tabs")) or any(item.get("saved") for item in case.get("file_attachments") or () if isinstance(item, dict))
                    if captured and has_detail: notice["details_status"] = "downloaded"
                    notice["capture_status"] = case.get("capture_status", "failed")
                    notice["capture_warnings"] = list(case.get("capture_warnings") or ())
                    if changed and key not in advanced_keys:
                        advance_notice_version(notice)
                        advanced_keys.add(key)
                        updated += 1
            failed_keys = {notice_key(client_id, value) for value in payload.get("failed_notice_ids") or () if normalize_text(value)}
            failed_cases = {state["notices"][key].get("case_id") for key in failed_keys if key in state["notices"]}
            for key, notice in state["notices"].items():
                if key in failed_keys or (notice.get("case_id") and notice.get("case_id") in failed_cases):
                    notice["capture_status"] = "failed"
                    notice["capture_warnings"] = sorted(set(notice.get("capture_warnings") or ()) | {"case_capture_failed"})
        return {"updated_count": updated, "case_count": len(payload.get("cases") or ())}
    def _notice_for_update(self, state: dict[str, Any], key: str, expected: int) -> dict[str, Any]:
        notice = state["notices"].get(key)
        if not notice or not notice.get("currently_present", True):
            raise NoticeNotFoundError("Notice was not found.")
        if notice.get("identity_kind") != "portal_id":
            raise ValueError("This notice does not yet have a stable portal ID.")
        if int((notice.get("user") or {}).get("edit_revision", 0)) != int(expected):
            raise NoticeRevisionError("This notice changed after it was opened.", current=self._summary(notice))
        return notice
    @staticmethod
    def _history(user: dict[str, Any], *, at: str, editor: str, field: str, action: str, old: Any, new: Any) -> None:
        user.setdefault("history", []).append({"at": at, "edited_by": normalize_text(editor), "field_name": field, "action": action, "old_value": old, "new_value": new})
    def update_fields(self, client_id: str, key: str, expected_revision: int, *, edited_by: str, updates: dict[str, Any], mutation: Callable[[str], AbstractContextManager] | None = None) -> dict[str, Any]:
        if set(updates) - EDITABLE_FIELDS: raise ValueError("Only notice fields can be edited.")
        with (mutation or self._mutation)(client_id) as state:
            notice = self._notice_for_update(state, key, expected_revision)
            user = notice.setdefault("user", {})
            workflow = user.setdefault("workflow_fields", default_workflow_fields())
            portal_overrides = user.setdefault("portal_overrides", {})
            edit_time = utc_now()
            for field, raw in updates.items():
                value = normalize_date(raw) if field in {"follow_up_due_date", "issue_date", "due_date"} and raw else normalize_text(raw)
                target = portal_overrides if field in PORTAL_EDITABLE_FIELDS else workflow
                old = effective_fields(notice)[0][field] if field in PORTAL_EDITABLE_FIELDS else target.get(field)
                if canonical_json(old) != canonical_json(value):
                    if field in PORTAL_EDITABLE_FIELDS and value == portal_editable_values(dict(notice.get("portal_fields") or {}))[field]: target.pop(field, None)
                    else: target[field] = value
                    self._history(user, at=edit_time, editor=edited_by, field=field, action="portal_override_updated" if field in PORTAL_EDITABLE_FIELDS else "workflow_updated", old=old, new=value)
            user["edit_revision"] = int(user.get("edit_revision", 0)) + 1
            result = self._summary(notice)
        return result
    def _selected(self, state: dict[str, Any], selection: NoticeSelection) -> list[dict[str, Any]]:
        selection.validate()
        if selection.notice_keys:
            return [state["notices"][key] for key in selection.notice_keys if key in state["notices"]]
        return [item for item in state["notices"].values() if matches_filter(self._summary(item), selection.filter_name)]
    def set_view_status(self, client_id: str, selection: NoticeSelection, seen: bool) -> dict[str, Any]:
        with self._mutation(client_id) as state:
            selected = self._selected(state, selection); ensure_stable_selection(selected); now = utc_now() if seen else None
            for notice in selected:
                if notice.get("identity_kind") == "portal_id":
                    notice["seen_version"] = int(notice.get("notice_version", 1)) if seen else None
                    notice["seen_at"] = now
            updated = [self._summary(item) for item in selected]; counts = self._counts([self._summary(item) for item in state["notices"].values() if item.get("currently_present", True)])
        return {"updated_count": len(selected), "notices": updated, "aggregate_counts": counts}
    def build_export(self, client_id: str, selection: NoticeSelection) -> list[dict[str, Any]]:
        state = self._load(client_id)
        return [self._summary(item) for item in self._selected(state, selection)]
