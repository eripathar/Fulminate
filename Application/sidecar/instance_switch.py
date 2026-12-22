"""Explicit graceful/force handover; no process is selected by its port alone."""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from Application.sidecar.process_identity import force_stop, process_stamp
from Application.sidecar.workspace_owner import WorkspaceBusy, WorkspaceOwner, canonical_key

GRACEFUL_WAIT_SECONDS = 30
MB_YESNO = 0x0004
MB_ICONQUESTION = 0x0020
MB_SETFOREGROUND = 0x00010000
MB_TOPMOST = 0x00040000
IDYES = 6


def confirm(message: str) -> bool:
    if os.environ.get("FULMINATE_RUNTIME_MODE") == "desktop" and os.name == "nt":
        # The Tauri splash lives in another process and is always on top.
        flags = MB_YESNO | MB_ICONQUESTION | MB_SETFOREGROUND | MB_TOPMOST
        return ctypes.windll.user32.MessageBoxW(None, message, "Fulminate", flags) == IDYES
    if not sys.stdin or not sys.stdin.isatty():
        return False  # Never consume a tool's stdio protocol as confirmation.
    try:
        return input(message + " [y/N]: ").strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        return False


def verified_owner(root: Path) -> dict:
    from Application.credentials.database import resolve_client_database_path
    shared = resolve_client_database_path().parent
    for path in (root / ".fulminate-owner.json", shared / ".fulminate-owner.json"):
        try:
            data = _verify_record(path, canonical_key(shared))
            return data
        except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
            continue
    raise RuntimeError("The existing workspace owner cannot be verified. Close Fulminate and retry.")


def _verify_record(path: Path, resource: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        parsed = urlsplit(data["base_url"])
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"}
                or not parsed.port or parsed.path or parsed.query or parsed.fragment
                or parsed.username or parsed.password):
            raise ValueError
        if process_stamp(int(data["pid"])) != data["created"]:
            raise ValueError
        response = httpx.get(data["base_url"] + "/internal/runtime/ready",
                             headers={"Authorization": "Bearer " + data["token"]},
                             timeout=2, trust_env=False)
        response.raise_for_status()
        payload = response.json()
        if (payload["pid"] != data["pid"] or payload["generation"] != data["generation"]
                or payload["workspace"] != data["workspace"]
                or payload["resource"] != resource or data["resource"] != resource):
            raise ValueError
        return data
    except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
        raise ValueError("Runtime owner verification failed.") from None


def wait_released(root: Path) -> bool:
    deadline = time.monotonic() + GRACEFUL_WAIT_SECONDS
    while time.monotonic() < deadline:
        try:
            with WorkspaceOwner(root, credential_guard=True):
                return True
        except WorkspaceBusy:
            time.sleep(0.2)
    return False


def offer_instance_switch(root: Path) -> None:
    data = verified_owner(root)
    message = "Fulminate is already running for this workspace."
    if data["workspace"] != canonical_key(root):
        message = "Another Fulminate folder is using the same account database."
    if not confirm(message + " Stop it gracefully and start here?"):
        raise WorkspaceBusy()
    try:
        response = httpx.post(data["base_url"] + "/internal/runtime/stop", headers={
            "Authorization": "Bearer " + data["token"],
            "X-Fulminate-Runtime-Generation": data["generation"],
        }, timeout=3, trust_env=False)
        response.raise_for_status()
    except httpx.HTTPError:
        pass  # Force is still an explicit, separately confirmed choice.
    while not wait_released(root):
        if confirm("Fulminate has not stopped. Force stop? Running work may be interrupted."):
            # Hold the process handle during identity comparison and termination.
            force_stop(int(data["pid"]), data["created"])
            if not wait_released(root):
                raise RuntimeError("The workspace is still in use. The new build was not started.")
            return
        if not confirm("Keep waiting for graceful shutdown?"):
            raise WorkspaceBusy()
