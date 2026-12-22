from __future__ import annotations

import atexit
import json
import os
import shutil
from Application.storage_cleanup import remove_tree
import tempfile
import time
import uuid
from pathlib import Path
from fastapi import HTTPException
from Application.storage_paths import processing_temp, private_directory

REVIEW_TTL_SECONDS = 10 * 60
_FINAL_RESULTS: dict[str, tuple[float, dict, object, bool]] = {}
_STAGING_DIRS: set[Path] = set()
_STAGING_CLIENTS: dict[Path, tuple[str, float]] = {}
_STAGING_OWNERS: dict[Path, str] = {}


def bind_staging_client(path: Path, client_id: str, owner: str = "") -> None:
    now = time.time()
    for item, (_, created) in list(_STAGING_CLIENTS.items()):
        if now - created > REVIEW_TTL_SECONDS:
            cleanup_staging(str(item))
            _STAGING_CLIENTS.pop(item, None)
            _STAGING_OWNERS.pop(item, None)
    _STAGING_CLIENTS[path.resolve()] = (client_id, now)
    _STAGING_OWNERS[path.resolve()] = str(owner or "")


def staging_owner(raw_path: str) -> str:
    """The person who created a staging folder ("" when unknown)."""
    return _STAGING_OWNERS.get(Path(raw_path).expanduser().resolve(), "")


def staging_reference(raw_path: str) -> tuple[str, str] | None:
    """(client, starter) of the import staging folder holding a file; None outside staging.

    Read-only: unlike staging_client it never expires or removes the folder, so a
    reconciliation using these files for this run is not interrupted."""
    candidate = Path(str(raw_path or "")).expanduser().resolve()
    root = processing_temp("return-imports")
    if candidate == root or root not in candidate.parents:
        return None
    folder = (root / candidate.relative_to(root).parts[0]).resolve()
    return _STAGING_CLIENTS.get(folder, ("", 0.0))[0], _STAGING_OWNERS.get(folder, "")


def staging_client(raw_path: str) -> str | None:
    candidate = Path(raw_path).expanduser().resolve()
    root = processing_temp("return-imports")
    if candidate == root or root in candidate.parents:
        entry = _STAGING_CLIENTS.get(candidate)
        if not entry:
            raise HTTPException(403, "This import staging folder is unavailable.")
        if time.time() - entry[1] > REVIEW_TTL_SECONDS:
            cleanup_staging(str(candidate))
            _STAGING_CLIENTS.pop(candidate, None)
            raise HTTPException(422, "This import review expired after 10 minutes. Select the files again.")
        return entry[0]
    return None


def create_staging_dir() -> Path:
    target = private_directory(processing_temp("return-imports")) / uuid.uuid4().hex
    target.mkdir(parents=True, exist_ok=False)
    _STAGING_DIRS.add(target.resolve())
    return target


def cleanup_staging(raw_path: str) -> bool:
    root = processing_temp("return-imports")
    raw = Path(str(raw_path or "")).expanduser()
    if raw.is_symlink() or raw.is_junction():
        return False
    candidate = raw.resolve()
    if candidate.parent != root or candidate not in _STAGING_DIRS:
        return False
    remove_tree(candidate, boundary=root, ignore_errors=True)
    if candidate.exists():
        return False
    _STAGING_DIRS.discard(candidate)
    return True


def ensure_review_fresh(source_dir: str) -> None:
    candidate = Path(source_dir).resolve()
    root = processing_temp("return-imports")
    try:
        candidate.relative_to(root)
    except ValueError:
        return
    if not candidate.exists():
        raise ValueError("This import review is no longer available. Select the files again.")
    if time.time() - candidate.stat().st_mtime > REVIEW_TTL_SECONDS:
        cleanup_staging(str(candidate))
        raise ValueError("This import review expired after 10 minutes. Select the files again.")


def _source_snapshot(path: Path) -> object:
    if not path.is_dir():
        return None
    def identity(item: Path) -> tuple[int, ...]:
        value = item.stat()
        return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns
    return [identity(path), [(item.name, identity(item)) for item in sorted(path.iterdir()) if item.is_file()]]


def request_cache_key(payload: dict, download_root: Path) -> str:
    source = Path(payload["source_dir"]).expanduser().resolve()
    values = {
        **payload, "source_dir": os.path.normcase(str(source)),
        "base_dir": os.path.normcase(str(download_root.resolve())),
        "selected_item_ids": sorted(payload["selected_item_ids"]),
        "source_snapshot": _source_snapshot(source),
    }
    return json.dumps(values, sort_keys=True, separators=(",", ":"))


def _cache_context(key: str) -> tuple[str, dict, object]:
    values = json.loads(key)
    snapshot = values.pop("source_snapshot")
    return json.dumps(values, sort_keys=True, separators=(",", ":")), values, snapshot


def cached_result(key: str) -> dict | None:
    now = time.time()
    for cached_key, (created, *_rest) in list(_FINAL_RESULTS.items()):
        if now - created > REVIEW_TTL_SECONDS:
            _FINAL_RESULTS.pop(cached_key, None)
    context, values, snapshot = _cache_context(key)
    cached = _FINAL_RESULTS.get(context)
    # Only an exact saved success may be replayed after its own cleanup.
    if cached and cached[3] and snapshot is None:
        return dict(cached[1])
    try:
        ensure_review_fresh(values["source_dir"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return dict(cached[1]) if cached and snapshot == cached[2] else None


def cache_result(key: str, result: dict, *, source_removed: bool = False) -> None:
    context, values, snapshot = _cache_context(key)
    source = Path(values["source_dir"])
    root = processing_temp("return-imports")
    removed = (source_removed and result.get("saved") is True
               and not result.get("remaining_missing") and not result.get("import_error")
               and source.parent == root and not source.exists() and snapshot is not None)
    _FINAL_RESULTS[context] = (time.time(), dict(result), snapshot, removed)


def _cleanup_all_staging() -> None:
    # Imports in helper/test processes do not confer ownership of another
    # running app's staging. Delete only directories created by this process.
    for directory in tuple(_STAGING_DIRS):
        try:
            cleanup_staging(str(directory))
        except (OSError, ValueError):
            pass


atexit.register(_cleanup_all_staging)
