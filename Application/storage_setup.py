"""One-time storage selection and guarded initialization."""
from __future__ import annotations

import json
import asyncio
import os
from pathlib import Path
from threading import RLock
from contextlib import ExitStack
from uuid import uuid4

from Application.business_workflows.settings_workflow import SETTINGS_LOCK, load_settings, save_settings
from Application.sidecar.remote_context import DefaultWorkspaceResolver
from Application.sidecar.workspace_owner import WorkspaceBusy, WorkspaceOwner, retain_until_process_exit
from Application.storage_paths import check_no_links, checked_path, documents_default, private_directory, saved_root, configuration_error

IDENTITY_FILE = ".fulminate-storage.json"
DRIVE_REMOTE = 4
_SELECTION_LOCK = RLock()


class StorageSetupError(ValueError):
    """Only deliberate, privacy-safe messages may cross the storage API."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def identity(root: Path, workspace: str) -> dict:
    check_no_links(root)
    check_no_links(root / IDENTITY_FILE)
    value = json.loads((root / IDENTITY_FILE).read_text(encoding="utf-8"))
    if (not isinstance(value, dict) or value.get("version") != 1
            or value.get("workspace_id") != workspace or value.get("state") not in {"initializing", "ready"}):
        raise ValueError("Storage identity does not match this installation. Restore the original settings and storage.")
    return value


def write_identity(root: Path, workspace: str, state: str) -> None:
    check_no_links(root)
    target = root / IDENTITY_FILE
    check_no_links(target)
    temporary = root / (".storage-" + uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump({"version": 1, "workspace_id": workspace, "state": state}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def probe_write(root: Path) -> None:
    source = root / (".fulminate-check-" + uuid4().hex)
    renamed = source.with_suffix(".renamed")
    try:
        with source.open("xb") as stream:
            stream.write(b"Fulminate storage check")
            stream.flush()
            os.fsync(stream.fileno())
        if source.read_bytes() != b"Fulminate storage check":
            raise OSError("Storage could not be read back.")
        source.rename(renamed)
        renamed.unlink()
    finally:
        source.unlink(missing_ok=True)
        renamed.unlink(missing_ok=True)


def onedrive_path(root: Path) -> bool:
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if raw := os.environ.get(key):
            if root.is_relative_to(Path(raw).absolute()):
                return True
    return any(part.lower().startswith("onedrive") for part in root.parts)


class StorageState:
    def __init__(self, app_root: Path) -> None:
        self.app_root = app_root
        self.root = saved_root(app_root)
        self.phase = "unconfigured" if self.root is None else "unavailable"
        self.message = configuration_error(app_root)
        if self.message:
            self.phase = "unavailable"
        self.leases = ExitStack()
        self.owner: WorkspaceOwner | None = None
        self.workspace = ""
        self.selected = asyncio.Event()
        self.error_code = "STORAGE_SETTINGS_INVALID" if self.message else ""

    def workspace_id(self) -> str:
        if self.root is not None:
            file = self.app_root / "app_settings.txt"
            if not file.exists():
                file = self.app_root / "app_settings.json"
            values = json.loads(file.read_text(encoding="utf-8-sig"))
            if not (values.get("workspace_id") or values.get("workspace id")):
                raise ValueError("Storage workspace identity is missing. Restore the original settings.")
        return DefaultWorkspaceResolver(self.app_root / "app_settings.txt", self.app_root / "app_settings.json").resolve()

    def prepare(self, existing_owner: WorkspaceOwner | None = None) -> bool:
        if self.root is None:
            return False
        stage = "identity"
        try:
            self.workspace = self.workspace_id()
            from Application.storage_cleanup import pinned_directory
            self.leases.enter_context(pinned_directory(self.root))
            if existing_owner is not None and existing_owner.root == self.root and existing_owner.stream is not None:
                # One-time existing installations may retain storage beside the
                # app. Reuse its already-held lock instead of locking it twice.
                self.owner = existing_owner
            else:
                self.owner = WorkspaceOwner(self.root)
                self.owner.__enter__()
                retain_until_process_exit(self.owner)
            record = identity(self.root, self.workspace)
            if record["state"] == "ready" and not checked_path(self.root, "app_data", "tool_runtime.sqlite3").is_file():
                raise StorageSetupError("STORAGE_DATABASE_MISSING", "The storage database is missing. Restore the original storage before continuing.")
            stage = "permissions"
            private_directory(checked_path(self.root, "app_data"))
            checked_path(self.root, "Downloads").mkdir(exist_ok=True)
            private_directory(checked_path(self.root, "Logs"))
            for name in ("Downloads", "app_data", "Logs"):
                self.leases.enter_context(pinned_directory(checked_path(self.root, name)))
            probe_write(self.root)
            return True
        except (OSError, ValueError, RuntimeError) as exc:
            from Application.mdlog import log_md
            from loguru import logger
            self.phase = "unavailable"
            if isinstance(exc, StorageSetupError):
                self.error_code, self.message = exc.code, str(exc)
            elif isinstance(exc, WorkspaceBusy):
                self.error_code, self.message = "STORAGE_IN_USE", "Storage is in use by another Fulminate process. Close that copy, then reopen this one."
            elif isinstance(exc, PermissionError):
                self.error_code, self.message = "STORAGE_ACCESS_DENIED", "Storage cannot be accessed. Check folder permissions, then reopen Fulminate."
            elif isinstance(exc, FileNotFoundError):
                self.error_code, self.message = "STORAGE_NOT_FOUND", "The selected storage or its identity file is missing. Reconnect or restore the original storage, then reopen Fulminate."
            else:
                self.error_code, self.message = "STORAGE_PREPARATION_FAILED", "Storage could not be verified. Restore the matching settings and storage, then reopen Fulminate."
            logger.warning("Storage preparation failed | stage={} | category={}", stage, type(exc).__name__)
            log_md("warning", f"Storage preparation failed | stage={stage} | code={self.error_code}")
            self.leases.close()
            if self.owner is not None and self.owner is not existing_owner:
                self.owner.__exit__()
                self.owner = None
            return False

    def mark_initialized(self) -> None:
        write_identity(self.root, self.workspace, "ready")

    def mark_ready(self) -> None:
        self.mark_initialized()
        self.phase = "ready"

    def status(self) -> dict:
        try:
            suggestion = str(documents_default())
        except OSError:
            suggestion = ""
        return {"state": self.phase, "suggested_path": suggestion,
                "path": str(self.root or ""), "message": self.message, "code": self.error_code}

    def validate(self, raw: str) -> Path:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute() or candidate.drive.startswith("\\\\") or ".." in candidate.parts or candidate == Path(candidate.anchor):
            raise StorageSetupError("STORAGE_INVALID_FOLDER", "Choose an absolute folder path, not a drive root.")
        candidate = candidate.absolute()
        if os.name == "nt":
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(candidate.anchor) == DRIVE_REMOTE:
                raise StorageSetupError("STORAGE_INVALID_FOLDER", "Network storage is not supported. Choose a local folder.")
        check_no_links(candidate)
        candidate = candidate.resolve()
        if candidate.drive.startswith("\\\\"):
            raise StorageSetupError("STORAGE_INVALID_FOLDER", "Network storage is not supported. Choose a local folder.")
        from Application.credentials.database import resolve_client_database_path
        for protected in (self.app_root, resolve_client_database_path().parent):
            protected = protected.resolve()
            if candidate.is_relative_to(protected) or protected.is_relative_to(candidate):
                raise StorageSetupError("STORAGE_INVALID_FOLDER", "Choose a folder separate from the application and account storage.")
        if candidate.exists():
            if not candidate.is_dir():
                raise StorageSetupError("STORAGE_INVALID_FOLDER", "Choose a folder, not a file.")
            if any(item.name != ".fulminate-workspace.lock" for item in candidate.iterdir()):
                if not (candidate / IDENTITY_FILE).is_file():
                    raise StorageSetupError("STORAGE_INVALID_FOLDER", "Choose an empty folder. This folder already contains files.")
                record = identity(candidate, self.workspace or self.workspace_id())
                if record["state"] != "initializing":
                    raise StorageSetupError("STORAGE_INVALID_FOLDER", "Choose an empty folder. Existing storage requires the original settings.")
                allowed = {IDENTITY_FILE, ".fulminate-workspace.lock", "app_data"}
                if any(item.name not in allowed for item in candidate.iterdir()):
                    raise ValueError("Incomplete storage contains unexpected files. Administrator recovery is required.")
                data = checked_path(candidate, "app_data")
                if data.exists() and (not data.is_dir() or any(data.iterdir())):
                    raise ValueError("Incomplete storage contains unexpected app data. Administrator recovery is required.")
        return candidate

    def select(self, raw: str, acknowledge_onedrive: bool) -> dict:
        # Resolve the UUID before SETTINGS_LOCK: the workspace resolver holds
        # its own lock while saving, so the opposite order could deadlock.
        with _SELECTION_LOCK:
            if self.phase != "unconfigured":
                if self.phase in {"initializing", "ready"} and Path(raw).expanduser().absolute() == self.root:
                    return {"onedrive_warning": False, "restart_required": False}
                raise ValueError("Storage setup is unavailable. Restore settings or restart.")
            configured = saved_root(self.app_root, reload=True)
            if configured is not None or configuration_error(self.app_root):
                self.phase = "unavailable"
                self.message = "Settings changed during setup. Close and reopen Fulminate to verify the saved storage."
                self.error_code = "STORAGE_SETTINGS_INVALID"
                raise StorageSetupError(self.error_code, self.message)
            candidate = self.validate(raw)
            if onedrive_path(candidate) and not acknowledge_onedrive:
                return {"onedrive_warning": True, "restart_required": False}
            try:
                self.workspace = self.workspace_id()
            except (OSError, ValueError):
                raise StorageSetupError("STORAGE_SETTINGS_SAVE_FAILED", "Fulminate cannot save its workspace settings. Check the application folder permissions and try again.") from None
            return self._select_locked(raw, acknowledge_onedrive)

    def _select_locked(self, raw: str, acknowledge_onedrive: bool) -> dict:
        with SETTINGS_LOCK:
            if self.phase != "unconfigured":
                raise ValueError("Storage setup is unavailable. Restore settings or restart.")
            values = dict(load_settings(self.app_root / "app_settings.txt", self.app_root / "app_settings.json").values)
            if values.get("storage_root") or values.get("storage root"):
                raise ValueError("Storage is already configured. Restart Fulminate.")
            candidate = self.validate(raw)
            if onedrive_path(candidate) and not acknowledge_onedrive:
                return {"onedrive_warning": True, "restart_required": False}
            workspace = self.workspace
            # Claim the folder before creating any private state. A second app
            # cannot initialize the same destination concurrently.
            from Application.storage_cleanup import pinned_directory
            with ExitStack() as leases:
                # Pin the nearest existing parent before creating descendants.
                parent = candidate.parent
                while not parent.exists():
                    parent = parent.parent
                leases.enter_context(pinned_directory(parent))
                candidate.mkdir(parents=True, exist_ok=True)
                leases.enter_context(pinned_directory(candidate))
                leases.enter_context(WorkspaceOwner(candidate))
                self.validate(str(candidate))
                if (candidate / IDENTITY_FILE).exists():
                    identity(candidate, workspace)
                write_identity(candidate, workspace, "initializing")
                private_directory(checked_path(candidate, "app_data"))
                probe_write(candidate)
                try:
                    probe_write(self.app_root)
                except OSError:
                    raise StorageSetupError("STORAGE_SETTINGS_SAVE_FAILED", "Fulminate cannot save settings in its application folder. Extract it to a writable folder and try again.") from None
                baseline = dict(load_settings(self.app_root / "app_settings.txt", self.app_root / "app_settings.json").values)
                try:
                    save_settings(self.app_root / "app_settings.txt", {**baseline, "storage_root": str(candidate)}, baseline=baseline)
                except (OSError, ValueError):
                    raise StorageSetupError("STORAGE_SETTINGS_SAVE_FAILED", "The storage location could not be saved. Check the application folder permissions and try again.") from None
            self.root = saved_root(self.app_root, reload=True)
            if self.root != candidate:
                self.phase = "unavailable"
                self.message, self.error_code = "The saved storage location could not be verified. Restore the original settings before continuing.", "STORAGE_SETTINGS_INVALID"
                raise StorageSetupError(self.error_code, self.message)
            self.phase, self.message, self.error_code = "initializing", "Preparing storage…", ""
            return {"onedrive_warning": False, "restart_required": False}
