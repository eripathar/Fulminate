"""Short-lived, server-held Tally import rows."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
from Application.storage_cleanup import remove_tree
import sqlite3
import time
import uuid
from typing import Any, Iterable, Mapping

TALLY_IMPORT_SECONDS = 2 * 60 * 60
_DATABASE_NAME = "import.sqlite3"


class TallyImportExpiredError(LookupError):
    pass


class TallyImportStore:
    def __init__(self, root: Path | None = None) -> None:
        self._root = Path(root).resolve() if root is not None else None

    @property
    def root(self) -> Path:
        if self._root is not None:
            return self._root
        from Application.sidecar.temp_cleanup import temp_directory
        return temp_directory("reco-imports").resolve()

    @root.setter
    def root(self, value: Path) -> None:
        self._root = Path(value).resolve()

    def create(self, rows: Iterable[Mapping[str, Any]], *, now: float | None = None) -> tuple[str, int]:
        import_ref = str(uuid.uuid4())
        directory = self.root / import_ref
        directory.mkdir(parents=True, exist_ok=False)
        created = float(time.time() if now is None else now)
        connection = sqlite3.connect(directory / _DATABASE_NAME)
        count = 0
        row_buffer: list[tuple[int, str]] = []
        try:
            connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            connection.execute("CREATE TABLE rows (position INTEGER PRIMARY KEY, payload_json TEXT NOT NULL)")
            for position, row in enumerate(rows):
                row_buffer.append((
                    position,
                    json.dumps(dict(row), ensure_ascii=False, separators=(",", ":"), default=str),
                ))
                if len(row_buffer) >= 500:
                    connection.executemany("INSERT INTO rows(position, payload_json) VALUES (?, ?)", row_buffer)
                    row_buffer.clear()
                count = position + 1
            if row_buffer:
                connection.executemany("INSERT INTO rows(position, payload_json) VALUES (?, ?)", row_buffer)
            connection.executemany(
                "INSERT INTO metadata(key, value) VALUES (?, ?)",
                (
                    ("import_ref", import_ref),
                    ("created_at_epoch", str(created)),
                    ("expires_at_epoch", str(created + TALLY_IMPORT_SECONDS)),
                    ("row_count", str(count)),
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            connection.close()
            remove_tree(directory, boundary=self.root, ignore_errors=True)
            raise
        finally:
            try:
                connection.close()
            except Exception:
                pass
        return import_ref, count

    def load_rows(self, import_ref: str, *, now: float | None = None) -> list[dict[str, Any]]:
        path = self._path(import_ref)
        if not path.is_file():
            raise TallyImportExpiredError("This Tally import expired. Import the files again.")
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            metadata = {str(key): str(value) for key, value in connection.execute("SELECT key, value FROM metadata")}
            expires = float(metadata.get("expires_at_epoch") or 0)
            if expires <= float(time.time() if now is None else now):
                raise TallyImportExpiredError("This Tally import expired. Import the files again.")
            return [
                dict(json.loads(payload))
                for (payload,) in connection.execute("SELECT payload_json FROM rows ORDER BY position")
            ]
        finally:
            connection.close()

    def row_count(self, import_ref: str, *, now: float | None = None) -> int:
        path = self._path(import_ref)
        if not path.is_file():
            raise TallyImportExpiredError("This Tally import expired. Import the files again.")
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            metadata = {str(key): str(value) for key, value in connection.execute("SELECT key, value FROM metadata")}
            if float(metadata.get("expires_at_epoch") or 0) <= float(time.time() if now is None else now):
                raise TallyImportExpiredError("This Tally import expired. Import the files again.")
            return int(metadata.get("row_count") or 0)
        finally:
            connection.close()

    def cleanup(self, *, remove_all: bool = False, now: float | None = None) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        current = float(time.time() if now is None else now)
        for directory in list(self.root.iterdir()):
            if not directory.is_dir():
                continue
            remove = bool(remove_all)
            if not remove:
                try:
                    connection = sqlite3.connect(f"file:{(directory / _DATABASE_NAME).as_posix()}?mode=ro", uri=True)
                    try:
                        expires = float(dict(connection.execute("SELECT key, value FROM metadata")).get("expires_at_epoch") or 0)
                    finally:
                        connection.close()
                    remove = expires <= current
                except Exception:
                    remove = True
            if remove:
                remove_tree(directory, boundary=self.root, ignore_errors=True)

    def _path(self, import_ref: str) -> Path:
        try:
            normalized = str(uuid.UUID(str(import_ref)))
            if normalized != str(import_ref):
                raise ValueError
        except ValueError as exc:
            raise TallyImportExpiredError("This Tally import expired. Import the files again.") from exc
        return self.root / normalized / _DATABASE_NAME


tally_import_store = TallyImportStore()

__all__ = [
    "TALLY_IMPORT_SECONDS",
    "TallyImportExpiredError",
    "TallyImportStore",
    "tally_import_store",
]
