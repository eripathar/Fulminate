"""Writable storage is independent of installation resources and credentials."""
from __future__ import annotations

import ctypes
import json
import os
import tempfile
from pathlib import Path
from threading import RLock

from Application.sidecar.config import resolve_app_root

_LOCK = RLock()
_ROOTS: dict[Path, Path | None] = {}
_ERRORS: dict[Path, str] = {}


def saved_root(app_root: Path | None = None, *, reload: bool = False) -> Path | None:
    app = resolve_app_root(app_root)
    with _LOCK:
        if reload:
            _ROOTS.pop(app, None)
            _ERRORS.pop(app, None)
        if app not in _ROOTS:
            file = app / "app_settings.txt"
            if not file.exists():
                file = app / "app_settings.json"
            try:
                text = file.read_text(encoding="utf-8-sig").strip() if file.exists() else ""
                if file.exists() and not text:
                    raise ValueError("Settings are empty.")
                values = json.loads(text) if text else {}
                raw = values.get("storage_root", values.get("storage root", ""))
                candidate = Path(str(raw)).expanduser() if raw else None
                if raw and (candidate is None or not candidate.is_absolute() or ".." in candidate.parts):
                    raise ValueError("Invalid configured storage location.")
                if candidate is not None:
                    check_no_links(candidate)
                    for name in ("Downloads", "app_data", "Logs"):
                        check_no_links(candidate / name)
                _ROOTS[app] = candidate.resolve() if candidate else None
            except (OSError, ValueError, TypeError, AttributeError):
                _ERRORS[app] = "Settings could not be read safely. Restore the original settings before continuing."
                _ROOTS[app] = None
        return _ROOTS[app]


def storage_root(app_root: Path | None = None) -> Path:
    # Path construction must be side-effect free during route imports. Bootstrap
    # gates prohibit using this placeholder before storage initialization.
    return saved_root(app_root) or resolve_app_root(app_root) / ".storage-unconfigured"


def app_data_root(app_root: Path | None = None) -> Path:
    return checked_path(storage_root(app_root), "app_data")


def logs_root(app_root: Path | None = None) -> Path:
    return checked_path(storage_root(app_root), "Logs")


def processing_temp(name: str, app_root: Path | None = None) -> Path:
    if not name or Path(name).name != name or name in {".", ".."}:
        raise ValueError("Invalid temporary storage name.")
    return checked_path(app_data_root(app_root), "temp", name)


def check_no_links(path: Path) -> None:
    path = Path(path).absolute()
    for part in reversed((path, *path.parents)):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if part.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked storage paths are not supported.")


def checked_path(root: Path, *parts: str) -> Path:
    root = Path(root).absolute()
    target = root.joinpath(*parts).absolute()
    if not target.is_relative_to(root) or ".." in target.parts:
        raise ValueError("Path is outside managed storage.")
    check_no_links(target)
    return target


def private_directory(path: Path) -> Path:
    from Application.storage_permissions import secure_directory
    from Application.storage_cleanup import pinned_directory
    check_no_links(path)
    parent = path.parent
    while not parent.exists():
        parent = parent.parent
    with pinned_directory(parent):
        path.mkdir(parents=True, exist_ok=True)
        with pinned_directory(path):
            secure_directory(path)
    return path


def browser_directory(name: str) -> Path:
    if name not in {"browser-sessions", "browser-profiles", "cdp-profiles"}:
        raise ValueError("Invalid browser state directory.")
    return checked_path(Path(tempfile.gettempdir()) / "Fulminate" / "Browser", name)


def documents_default() -> Path:
    if os.name != "nt":
        return Path.home() / "Documents" / "Fulminate"
    from uuid import UUID
    # SHGetKnownFolderPath respects Documents redirection, including OneDrive.
    folder_id = (ctypes.c_byte * 16).from_buffer_copy(UUID("fdd39ad0-238f-46af-adb4-6c85480369c7").bytes_le)
    output = ctypes.c_void_p()
    result = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(output))
    if result != 0:
        raise OSError("Windows Documents location is unavailable.")
    try:
        return Path(ctypes.wstring_at(output)) / "Fulminate"
    finally:
        ctypes.windll.ole32.CoTaskMemFree(output)


def configuration_error(app_root: Path) -> str:
    saved_root(app_root)
    return _ERRORS.get(resolve_app_root(app_root), "")
