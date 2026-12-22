"""
session_persistence.py
Save and restore the GST portal browser session (cookies + localStorage)
across browser mode switches and app restarts.

File location: ./app_data/temp/browser-sessions/gst_session.json
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from loguru import logger
from Application.sidecar.config import resolve_app_root
from Application.sidecar.temp_cleanup import temp_directory

SESSION_MAX_AGE_SECONDS = 24 * 60 * 60
SESSION_DIR = temp_directory("browser-sessions")
SESSION_FILE = SESSION_DIR / "gst_session.json"
LEGACY_SESSION_FILE = resolve_app_root() / "app_data" / "session" / "gst_session.json"


def _ensure_dir() -> None:
    from Application.storage_paths import private_directory
    private_directory(SESSION_DIR)


def _prepare_session_file() -> Optional[Path]:
    if not SESSION_FILE.exists() and LEGACY_SESSION_FILE.is_file():
        if time.time() - LEGACY_SESSION_FILE.stat().st_mtime <= SESSION_MAX_AGE_SECONDS:
            _ensure_dir()
            LEGACY_SESSION_FILE.replace(SESSION_FILE)
        else:
            LEGACY_SESSION_FILE.unlink(missing_ok=True)
    if not SESSION_FILE.exists():
        return None
    if time.time() - SESSION_FILE.stat().st_mtime > SESSION_MAX_AGE_SECONDS:
        delete_session()
        return None
    return SESSION_FILE


def save_session(storage_state: dict) -> None:
    """Atomically write storage_state to disk."""
    _ensure_dir()
    payload = {"storage_state": storage_state}
    tmp = SESSION_FILE.with_suffix(".json.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        tmp.replace(SESSION_FILE)
        cookies = storage_state.get("cookies") or []
        logger.info("Browser session saved to {} ({} cookies)", SESSION_FILE, len(cookies))
    except Exception as exc:
        logger.warning("Failed to save browser session: {}", exc)
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


def load_session() -> Optional[dict]:
    """
    Load saved session from disk.
    Returns storage_state dict or None if no file exists or file is corrupt.
    """
    session_file = _prepare_session_file()
    if session_file is None:
        return None
    try:
        with open(session_file, encoding="utf-8") as f:
            payload = json.load(f)
        storage_state = payload.get("storage_state") or {}
        if not isinstance(storage_state, dict):
            raise ValueError("storage_state is not a dict")
        cookies = storage_state.get("cookies", [])
        logger.info("Browser session loaded: {} cookies", len(cookies))
        return storage_state
    except Exception as exc:
        logger.warning("Could not load browser session (will start fresh): {}", exc)
        return None


def delete_session() -> None:
    """Remove the saved session file."""
    try:
        SESSION_FILE.unlink(missing_ok=True)
        LEGACY_SESSION_FILE.unlink(missing_ok=True)
        logger.info("Browser session file deleted")
    except Exception as exc:
        logger.warning("Failed to delete browser session file: {}", exc)


def session_exists() -> bool:
    session_file = _prepare_session_file()
    return session_file is not None and session_file.stat().st_size > 10
