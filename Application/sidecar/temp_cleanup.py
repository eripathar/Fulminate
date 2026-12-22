from __future__ import annotations

from Application.storage_cleanup import remove_tree
import time
from pathlib import Path

from Application.sidecar.config import resolve_app_root
from Application.storage_paths import app_data_root


LEGACY_TEMP_DIRECTORY_NAMES = ("reco-jobs", "reco-imports", "mcp_artifacts")
TEMP_DIRECTORY_NAMES = (*LEGACY_TEMP_DIRECTORY_NAMES, "notice-locks", "browser-sessions", "browser-profiles")
BROWSER_PROFILE_MAX_AGE_SECONDS = 7 * 24 * 60 * 60


def temp_root(app_root: str | Path | None = None) -> Path:
    return app_data_root(app_root) / "temp"


def temp_directory(name: str, app_root: str | Path | None = None) -> Path:
    if name not in TEMP_DIRECTORY_NAMES:
        raise ValueError("Unknown temporary-data directory.")
    from Application.storage_paths import browser_directory, checked_path
    if name in {"browser-sessions", "browser-profiles"}:
        return browser_directory(name)
    return checked_path(temp_root(app_root), name)


def cleanup_legacy_temp_directories(app_root: str | Path | None = None) -> None:
    app_data = app_data_root(app_root)
    for name in LEGACY_TEMP_DIRECTORY_NAMES:
        target = app_data / name
        if target.parent != app_data:
            raise RuntimeError("Temporary cleanup target is outside app_data.")
        remove_tree(target, boundary=app_data, ignore_errors=True)
    obsolete_downloads = app_data / "downloads"
    try:
        if obsolete_downloads.is_dir() and not any(obsolete_downloads.iterdir()):
            obsolete_downloads.rmdir()
    except OSError:
        pass
    cleanup_stale_browser_profiles(app_root)


def cleanup_stale_browser_profiles(
    app_root: str | Path | None = None,
    *,
    now: float | None = None,
    max_age_seconds: int = BROWSER_PROFILE_MAX_AGE_SECONDS,
) -> None:
    resolved_root = resolve_app_root(app_root)
    cutoff = float(time.time() if now is None else now) - max(1, int(max_age_seconds))
    candidates: list[Path] = []
    profile_root = temp_directory("browser-profiles", resolved_root)
    if profile_root.is_dir():
        for browser in profile_root.iterdir():
            if browser.is_dir():
                candidates.extend(path for path in browser.iterdir() if path.is_dir())
    for directory in candidates:
        try:
            owner = directory / ".fulminate-browser-owner"
            if owner.exists():
                from Application.browser_core.cdp_runtime import _is_process_alive
                if _is_process_alive(int(owner.read_text(encoding="ascii"))):
                    continue
            latest = max(
                (path.stat().st_mtime for path in directory.rglob("*") if path.is_file()),
                default=directory.stat().st_mtime,
            )
            if latest < cutoff:
                remove_tree(directory, boundary=directory.parent, ignore_errors=True)
        except (OSError, ValueError):
            continue
