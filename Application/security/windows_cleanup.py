"""Allowlisted cleanup operations. No caller-supplied deletion paths."""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from Application.credentials.crypto import ACTIVE_KEY_VERSION, KEYRING_SERVICE, SystemKeyStore
from Application.credentials.database import resolve_client_database_path
from Application.sidecar.runtime_locator import LOCATOR_NAMES
from Application.sidecar.config import resolve_app_root
from Application.sidecar.workspace_owner import WorkspaceOwner
from Application.storage_cleanup import pinned_directory, remove_tree
from Application.storage_paths import check_no_links
from Application.security.windows_cleanup_os import (
    RUNNING, SESSION_TARGET, assert_stopped, delete_desktop, desktop_present, process_exists, stable_file, verify_user,
)

BACKUP_WARNING = ("Back up before deleting. This permanently removes Fulminate accounts, client records, "
                  "and saved client/portal credentials. Keeping downloaded files is not a complete backup. "
                  "Deletion can fail partway through.")


def _check_settings_rename_access(path: Path) -> None:
    if os.name == "nt":
        from Application.storage_cleanup import _windows_handle
        # Request DELETE access without marking the file for deletion.
        with _windows_handle(path, deleting=True):
            pass


def _settings_preflight(app: Path, stack: ExitStack) -> list[Path]:
    """Check the settings and app directory before deleting account data."""
    stack.enter_context(pinned_directory(app))
    settings = []
    for name in ("app_settings.txt", "app_settings.json"):
        path = app / name
        check_no_links(path)
        if path.exists():
            with stable_file(path):
                pass
            _check_settings_rename_access(path)
            settings.append(path)
    probe = app / (".cleanup-check-" + uuid.uuid4().hex)
    created = False
    try:
        with probe.open("xb"):
            created = True
    finally:
        if created:
            probe.unlink(missing_ok=True)
    return settings


def _backup_settings(settings: list[Path]) -> None:
    for path in settings:
        check_no_links(path)
        backup = path.with_name(path.name + ".deep-cleanup-" + uuid.uuid4().hex + ".bak")
        check_no_links(backup)
        if backup.exists():
            raise FileExistsError("Settings backup already exists.")
        path.rename(backup)


@dataclass(frozen=True)
class Resource:
    label: str
    path: Path | None
    kind: str
    scope: str = "deep"


def inventory(app: Path) -> list[Resource]:
    app = app.absolute()
    protected = [app]
    for name in ("app_settings.txt", "app_settings.json"):
        settings = app / name
        check_no_links(settings)
        if settings.exists():
            values = json.loads(settings.read_text(encoding="utf-8-sig"))
            raw = values.get("storage_root", values.get("storage root"))
            if raw:
                storage = Path(raw)
                if not storage.is_absolute() or ".." in storage.parts:
                    raise ValueError("The protected storage path cannot be verified.")
                check_no_links(storage)
                protected.append(storage.resolve())
    local_raw = os.environ.get("LOCALAPPDATA", "")
    if not local_raw:
        raise ValueError("Windows local application data is unavailable.")
    local = Path(local_raw)
    database = resolve_client_database_path()
    resources = [Resource("Account database" + suffix, database.with_name(database.name + suffix), "database")
                 for suffix in ("", "-journal", "-wal", "-shm")]
    browser = Path(tempfile.gettempdir()) / "Fulminate" / "Browser"
    resources += [Resource(name, browser / name, "tree", "temporary")
                  for name in ("browser-sessions", "browser-profiles", "cdp-profiles")]
    resources.extend(Resource("Desktop browser data", local / name, "tree")
                     for name in ("com.fulminate.dev", "com.gstrapp.dev"))
    for filename in LOCATOR_NAMES.values():
        path = local / "Fulminate" / filename
        resources.extend([Resource("Runtime discovery", path, "locator"),
                          Resource("Runtime discovery lock", path.with_suffix(".lock"), "file")])
    resources += [Resource(KEYRING_SERVICE + "/" + ACTIVE_KEY_VERSION, None, "key"),
                  Resource(SESSION_TARGET, None, "desktop")]
    for resource in resources:
        path = resource.path
        if path is None:
            continue
        if (not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts
                or path == Path(path.anchor)):
            raise ValueError("An unexpected cleanup path was rejected.")
        check_no_links(path)
        if any(path.is_relative_to(root) or root.is_relative_to(path) for root in protected):
            raise ValueError("A cleanup path overlaps protected application or storage files.")
        for ancestor in (path, *path.parents):
            if (ancestor / ".fulminate-storage.json").exists():
                raise ValueError("A cleanup path overlaps protected storage.")
    return resources


def scan(resources: list[Resource]) -> list[dict]:
    result = []
    for resource in resources:
        try:
            if resource.kind == "key": present = bool(SystemKeyStore().get(ACTIVE_KEY_VERSION))
            elif resource.kind == "desktop": present = desktop_present()
            else:
                check_no_links(resource.path)
                resource.path.stat()
                present = True
            status = "present" if present else "missing"
        except FileNotFoundError:
            status = "missing"
        except Exception:
            status = "inaccessible"
        result.append({"resource": resource.label, "target": str(resource.path or resource.label),
                       "scope": resource.scope, "status": status})
    return result


def remove_resource(resource: Resource) -> None:
    path = resource.path
    if resource.kind == "key":
        SystemKeyStore().delete(ACTIVE_KEY_VERSION)
    elif resource.kind == "desktop":
        delete_desktop()
    elif path.exists():
        check_no_links(path)
        if resource.kind == "tree":
            remove_tree(path, boundary=path.parent)
        else:
            with pinned_directory(path.parent):
                if os.name == "nt":
                    from Application.storage_cleanup import _delete_handle
                    _delete_handle(path)
                else: path.unlink()


def _preflight(resources: list[Resource], stack: ExitStack) -> None:
    from Application.sidecar.process_identity import process_stamp
    for resource in resources:
        path = resource.path
        if path is None or not path.exists():
            continue
        check_no_links(path)
        stack.enter_context(pinned_directory(path.parent))
        if resource.kind == "locator":
            payload = json.loads(path.read_text(encoding="utf-8"))
            pid, created = int(payload["pid"]), str(payload["created"])
            try:
                if process_stamp(pid) == created: raise RuntimeError(RUNNING)
            except (FileNotFoundError, ProcessLookupError):
                pass
            except OSError:
                if process_exists(pid):
                    raise OSError("Runtime ownership cannot be verified.") from None
        files = path.rglob("*") if resource.kind == "tree" else [path]
        for child in files:
            check_no_links(child)
            if child.name == ".fulminate-storage.json":
                raise ValueError("Protected storage was found inside a cleanup target.")
            if child.name in {".fulminate-browser-owner", ".fulminate-cdp-owner"}:
                if process_exists(int(child.read_text(encoding="ascii"))):
                    raise RuntimeError(RUNNING)
            if child.is_file():
                with stable_file(child): pass


def clean(resources: list[Resource], operation: str) -> dict:
    if operation not in {"temporary", "deep"}:
        raise ValueError("Unknown cleanup operation.")
    sid = verify_user()
    if resources != inventory(Path(resolve_app_root())):
        raise ValueError("The fixed cleanup inventory changed. Run scan again.")
    selected = [r for r in resources if operation == "deep" or r.scope == "temporary"]
    paths = [r.path for r in resources if r.path is not None]
    assert_stopped(sid, paths)
    database = next(r.path for r in resources if r.kind == "database")
    # The shared lock also excludes startup in a different portable extraction.
    with ExitStack() as stack:
        check_no_links(database.parent)
        database.parent.mkdir(parents=True, exist_ok=True)
        stack.enter_context(pinned_directory(database.parent))
        check_no_links(database.parent / ".fulminate-workspace.lock")
        stack.enter_context(WorkspaceOwner(database.parent))
        if resources != inventory(Path(resolve_app_root())):
            raise ValueError("The fixed cleanup inventory changed. Run scan again.")
        assert_stopped(sid, paths)
        _preflight(selected, stack)
        settings = _settings_preflight(Path(resolve_app_root()), stack) if operation == "deep" else []
        removed, errors = [], []
        for resource in selected:
            if resource.kind == "key" and any(r.path.exists() for r in selected if r.kind == "database"):
                errors.append("Account files remain. The encryption key was preserved; cleanup is incomplete.")
                continue
            try:
                remove_resource(resource)
                removed.append(resource.label)
            except Exception:
                errors.append(resource.label + " could not be removed.")
                if resource.kind == "database":
                    errors.append("Database removal stopped. Deleted files are not recoverable merely by keeping the key.")
                    break
        final = scan(selected)
        incomplete = any(row["status"] != "missing" for row in final)
        if any(row["scope"] == "deep" and row["resource"] == KEYRING_SERVICE + "/" + ACTIVE_KEY_VERSION
               and row["status"] != "missing" for row in final):
            errors.append("The credential key remains. Fresh setup is blocked; close Fulminate and retry deep cleanup.")
        if operation == "deep" and not errors and not incomplete:
            try:
                _backup_settings(settings)
            except OSError:
                errors.append("Settings could not be backed up. Cleanup is incomplete; retry deep cleanup.")
        return {"result": "partial" if errors or incomplete else "complete", "processed": len(removed),
                "errors": errors, "resources": final}
