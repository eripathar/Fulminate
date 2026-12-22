from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

SCHEMA_VERSION = 1
ATOMIC_REPLACE_ATTEMPTS = 5
_SPACE_RE = re.compile(r"\s+")
_CLIENT_ID_RE = re.compile(r"^cl_[0-9a-f]{32}$")
_LOCKS: dict[str, asyncio.Lock] = {}


class NoticeStateError(RuntimeError):
    pass


class NoticeStateVersionError(NoticeStateError):
    pass


class StaleNoticeRevisionError(NoticeStateError):
    pass


@dataclass(frozen=True)
class ScanApplyResult:
    state: dict
    new_count: int
    updated_count: int
    unchanged_count: int
    recovered: bool = False


def discovery_lock(client_id: str) -> asyncio.Lock:
    return _LOCKS.setdefault(str(client_id), asyncio.Lock())


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_text(value: object) -> str:
    return _SPACE_RE.sub(" ", str(value or "")).strip()


def _key(value: object) -> str:
    return normalize_text(value).casefold()


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def action_signatures(row: dict) -> list[dict]:
    counts: dict[tuple[str, str], int] = {}
    for action in row.get("actions") or ():
        signature = (
            _key(action.get("label")),
            _key(action.get("classification")) or "unknown",
        )
        counts[signature] = counts.get(signature, 0) + 1
    return [
        {"label": label, "classification": classification, "count": count}
        for (label, classification), count in sorted(counts.items())
    ]


def safe_row(raw: dict) -> dict:
    row = {
        name: normalize_text(raw.get(name))
        for name in ("notice_id", "type", "description", "issued_date", "due_date", "action")
    }
    row["actions"] = [
        {
            "label": normalize_text(item.get("label")),
            "classification": normalize_text(item.get("classification")) or "unknown",
        }
        for item in raw.get("actions") or ()
    ]
    row["extra_columns"] = {
        normalize_text(key): normalize_text(value)
        for key, value in dict(raw.get("extra_columns") or {}).items()
        if normalize_text(key) and normalize_text(value)
    }
    if raw.get("identity_conflict"):
        row["identity_conflict"] = True
        row["source_variants"] = [safe_row(item) for item in raw.get("source_variants") or ()]
    return row


def line_fingerprint(row: dict) -> str:
    payload = {
        name: _key(row.get(name))
        for name in ("notice_id", "type", "description", "issued_date", "due_date")
    }
    payload["actions"] = action_signatures(row)
    payload["extra_columns"] = {
        _key(key): _key(value)
        for key, value in sorted(dict(row.get("extra_columns") or {}).items())
    }
    return _sha(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def entry_identity(client_id: str, row: dict) -> tuple[str, str]:
    notice_id = _key(row.get("notice_id"))
    if notice_id:
        return _sha(client_id, notice_id), "portal_id"
    return _sha(client_id, line_fingerprint(row)), "provisional"


class NoticeStateRepository:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _path(self, client_id: str) -> Path:
        if not _CLIENT_ID_RE.fullmatch(str(client_id or "")):
            raise NoticeStateError("A valid client is required.")
        return self.root / f"{client_id}.json"

    @staticmethod
    def empty(client_id: str) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "client_id": client_id,
            "revision": 0,
            "scan_sequence": 0,
            "last_checked_at": "",
            "last_scan_status": "",
            "entries": [],
        }

    @staticmethod
    def _validate(state: dict, client_id: str) -> dict:
        if not isinstance(state, dict) or not isinstance(state.get("entries"), list):
            raise NoticeStateError("Notice discovery state is malformed.")
        if state.get("schema_version") != SCHEMA_VERSION:
            raise NoticeStateVersionError("Notice discovery state uses an unsupported version.")
        if state.get("client_id") != client_id:
            raise NoticeStateError("Notice discovery state belongs to a different client.")
        if any(not isinstance(item, dict) or not item.get("entry_id") for item in state["entries"]):
            raise NoticeStateError("Notice discovery state contains an invalid entry.")
        return state

    def load(self, client_id: str) -> tuple[dict, bool]:
        path = self._path(client_id)
        if not path.exists():
            return self.empty(client_id), False
        try:
            return self._validate(json.loads(path.read_text(encoding="utf-8")), client_id), False
        except NoticeStateVersionError:
            raise
        except Exception:
            backup = path.with_suffix(path.suffix + ".bak")
            try:
                recovered = self._validate(json.loads(backup.read_text(encoding="utf-8")), client_id)
            except Exception as exc:
                raise NoticeStateError(
                    "Notice discovery state and its backup could not be read."
                ) from exc
            self._write(path, recovered, preserve_primary=False)
            return recovered, True

    def _write(self, path: Path, state: dict, *, preserve_primary: bool = True) -> None:
        self._validate(state, str(state.get("client_id", "")))
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if preserve_primary and path.exists():
                shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
            for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
                try:
                    os.replace(temp_name, path)
                    break
                except PermissionError:
                    if attempt + 1 >= ATOMIC_REPLACE_ATTEMPTS:
                        raise
                    time.sleep(0.05 * (attempt + 1))
            backup = path.with_suffix(path.suffix + ".bak")
            if preserve_primary and not backup.exists():
                shutil.copy2(path, backup)
        finally:
            Path(temp_name).unlink(missing_ok=True)

    def save(self, client_id: str, state: dict) -> None:
        self._validate(state, client_id)
        self._write(self._path(client_id), state)

    def apply_scan(
        self,
        client_id: str,
        rows: Iterable[dict],
        *,
        scan_status: str,
        detailed_baseline_ids: Iterable[str] = (),
        initialize_as_baseline: bool = False,
        checked_at: str | None = None,
    ) -> ScanApplyResult:
        state, recovered = self.load(client_id)
        entries = {item["entry_id"]: dict(item) for item in state["entries"]}
        baseline = {_key(value) for value in detailed_baseline_ids if normalize_text(value)}
        now = checked_at or utc_now()
        new_count = updated_count = unchanged_count = 0
        changed = False

        for raw in rows:
            row = safe_row(dict(raw))
            entry_id, identity_kind = entry_identity(client_id, row)
            fingerprint = line_fingerprint(row)
            entry = entries.get(entry_id)
            if entry is None:
                known = (
                    _key(row.get("notice_id")) in baseline
                    or (initialize_as_baseline and int(state.get("scan_sequence", 0)) == 0)
                )
                entries[entry_id] = {
                    "entry_id": entry_id,
                    "identity_kind": identity_kind,
                    "portal_notice_id": row.get("notice_id", ""),
                    "latest_row": row,
                    "line_fingerprint": fingerprint,
                    "action_signatures": action_signatures(row),
                    "first_seen_at": now,
                    "last_seen_at": now,
                    "last_changed_at": now,
                    "status": "known" if known else "new",
                    "reviewed_at": now if known else None,
                    "reviewed_revision": None,
                }
                changed = True
                if known:
                    unchanged_count += 1
                else:
                    new_count += 1
                continue
            entry["last_seen_at"] = now
            if entry.get("line_fingerprint") == fingerprint:
                unchanged_count += 1
                continue
            entry.update({
                "latest_row": row,
                "line_fingerprint": fingerprint,
                "action_signatures": action_signatures(row),
                "last_changed_at": now,
                "status": "new" if entry.get("status") == "new" else "updated",
                "reviewed_at": None,
                "reviewed_revision": None,
            })
            changed = True
            if entry["status"] == "new":
                new_count += 1
            else:
                updated_count += 1

        next_state = dict(state)
        next_state.update({
            "revision": int(state.get("revision", 0)) + (1 if changed else 0),
            "scan_sequence": int(state.get("scan_sequence", 0)) + 1,
            "last_checked_at": now,
            "last_scan_status": scan_status,
            "entries": list(entries.values()),
        })
        self.save(client_id, next_state)
        return ScanApplyResult(next_state, new_count, updated_count, unchanged_count, recovered)

    def mark_detail_updated(
        self,
        client_id: str,
        notice_ids: Iterable[str],
        *,
        changed_at: str | None = None,
    ) -> tuple[dict, int]:
        state, _recovered = self.load(client_id)
        selected = {_key(value) for value in notice_ids if normalize_text(value)}
        if not selected:
            return state, 0
        now = changed_at or utc_now()
        changed = 0
        for entry in state["entries"]:
            if _key(entry.get("portal_notice_id")) not in selected:
                continue
            if entry.get("status") != "new":
                entry["status"] = "updated"
            entry["detail_changed_at"] = now
            entry["reviewed_at"] = None
            entry["reviewed_revision"] = None
            changed += 1
        if changed:
            state["revision"] = int(state.get("revision", 0)) + 1
            self.save(client_id, state)
        return state, changed

    def mark_reviewed(
        self,
        client_id: str,
        *,
        expected_revision: int,
        entry_ids: Iterable[str] = (),
        review_all: bool = False,
    ) -> tuple[dict, int, str]:
        state, _recovered = self.load(client_id)
        if int(state.get("revision", 0)) != int(expected_revision):
            raise StaleNoticeRevisionError("Notices changed since this page was loaded.")
        selected = {str(value) for value in entry_ids}
        now = utc_now()
        changed = 0
        for entry in state["entries"]:
            if (review_all or entry.get("entry_id") in selected) and entry.get("status") in {"new", "updated"}:
                entry["status"] = "known"
                entry["reviewed_at"] = now
                changed += 1
        if changed:
            state["revision"] = int(state.get("revision", 0)) + 1
            for entry in state["entries"]:
                if entry.get("reviewed_at") == now:
                    entry["reviewed_revision"] = state["revision"]
            self.save(client_id, state)
        return state, changed, now
