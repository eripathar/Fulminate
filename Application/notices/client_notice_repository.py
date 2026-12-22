from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Callable, Iterator

from Application.notices.notice_json_repository import JsonNoticeRepository, _client_lock, _os_lock
from Application.notices.notice_repository import NoticeNotFoundError, NoticeRevisionError, NoticeStateVersionError, project_upcoming_notice
from Application.storage_paths import check_no_links


class ClientNoticeRepository(JsonNoticeRepository):
    """Store one notice-state document in each resolved client Notices folder."""

    def __init__(
        self,
        path_resolver: Callable[[str], Path],
        *,
        legacy_root: Path,
        lock_root: Path | None = None,
    ) -> None:
        super().__init__(legacy_root)
        self._path_resolver = path_resolver
        self._legacy_root = Path(legacy_root)
        self._lock_root = Path(lock_root) if lock_root is not None else self._legacy_root / ".locks"
        self._migration_guard = threading.Lock()

    def path_for(self, client_id: str) -> Path:
        validated = self._validate_client_id(client_id)
        destination = Path(self._path_resolver(validated))
        self._migrate_legacy(validated, destination)
        return destination

    def _read_canonical(self, client_id: str, gstin: str, destination: Path) -> dict:
        check_no_links(destination)
        state = self._validate(client_id, json.loads(destination.read_text(encoding="utf-8-sig")))
        if state["client"].get("gstin", "").strip().upper() != gstin:
            raise NoticeStateVersionError("Notice state belongs to a different GST registration.")
        self._migrate_view_status(state)
        return state

    def read_current(
        self, client_id: str, gstin: str, destination: Path, notice_key: str | None = None,
        *, today: date, horizon: str | None, for_edit: bool = False,
    ) -> tuple[int, list[dict[str, object]]]:
        """Read the canonical snapshot and its revision without touching rollback copies."""
        validated = self._validate_client_id(client_id)
        try:
            try:
                state = self._read_canonical(validated, gstin, destination)
            except FileNotFoundError:
                return 0, []
            revision = int(state.get("store_revision", 0))
            notices = state["notices"]
            if for_edit:
                item = notices.get(notice_key)
                editable = item and item.get("currently_present", True) and item.get("identity_kind") == "portal_id"
                return revision, [self._summary(item)] if editable else []
            candidates = (notices.get(notice_key),) if notice_key is not None else notices.values()
            projected = (
                project_upcoming_notice(item, today=today, horizon=horizon)
                for item in candidates if item and item.get("currently_present", True)
            )
            return revision, [item for item in projected if item is not None]
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise NoticeStateVersionError("Notice state could not be read safely.") from exc

    @staticmethod
    def _validate_client_id(client_id: str) -> str:
        from Application.notices.notice_repository import validate_client_id

        return validate_client_id(client_id)

    def _migrate_legacy(self, client_id: str, destination: Path) -> None:
        if destination.exists():
            return
        legacy = self._legacy_root / f"{client_id}.json"
        if not legacy.is_file():
            return
        with self._migration_guard:
            if destination.exists() or not legacy.is_file():
                return
            try:
                state = json.loads(legacy.read_text(encoding="utf-8-sig"))
                self._validate(client_id, state)
            except NoticeStateVersionError:
                raise
            except Exception as exc:
                raise NoticeStateVersionError("Legacy notice state could not be migrated safely.") from exc
            destination.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(
                prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
            )
            try:
                with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                    json.dump(state, stream, ensure_ascii=False, indent=2)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, destination)
            finally:
                Path(temporary).unlink(missing_ok=True)

    @contextmanager
    def _locked(self, client_id: str) -> Iterator[None]:
        validated = self._validate_client_id(client_id)
        lock_path = self._lock_root / f"{validated}.lock"
        with _client_lock(validated), _os_lock(lock_path):
            yield

    @contextmanager
    def _mutation(self, client_id: str) -> Iterator[dict[str, object]]:
        with self._locked(client_id):
            state = self._load(client_id, fresh=True)
            yield state
            state["store_revision"] = int(state.get("store_revision", 0)) + 1
            self._write(client_id, state)

    @contextmanager
    def edit_canonical(
        self, client_id: str, gstin: str, destination: Path, verify_access: Callable[[], None],
    ) -> Iterator[dict[str, object]]:
        with self._locked(client_id):
            verify_access()
            try:
                original = destination.stat()
                state = self._read_canonical(client_id, gstin, destination)
                yield state

                def verify_write() -> None:
                    check_no_links(destination)
                    current = destination.stat()
                    if not os.path.samestat(original, current) or original.st_mtime_ns != current.st_mtime_ns:
                        raise NoticeRevisionError("This notice changed after it was opened.")
                    verify_access()

                state["store_revision"] = int(state.get("store_revision", 0)) + 1
                self._write(client_id, state, path=destination, before_replace=verify_write)
            except FileNotFoundError as exc:
                raise NoticeNotFoundError("The saved notice is unavailable for editing.") from exc
            except (AttributeError, KeyError, TypeError, json.JSONDecodeError) as exc:
                raise NoticeStateVersionError("Notice state could not be read safely.") from exc
