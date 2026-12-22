"""Manual download capture endpoints.

There are two coexisting flows here:

OLD (banner Save-As modal) — disabled by default; kept for power-user revert:
    GET  /api/manual-download/pending   → captured-but-not-saved download
    GET  /api/manual-download/file      → FileResponse (the captured temp file)
    POST /api/manual-download/save      → copy temp file to a user-picked path
    POST /api/manual-download/dismiss   → clears the pending state

NEW (auto-save + toast notifications) — active default:
    GET  /api/manual-download/recent           → queue of recent auto-saves
    POST /api/manual-download/recent/ack       → trim the queue
    POST /api/manual-download/open             → OS-open a saved file
    POST /api/manual-download/reveal-in-folder → reveal the saved file in its folder
"""
from __future__ import annotations

import os
import shutil
import subprocess
from collections import deque
from pathlib import Path
from typing import Any, Mapping, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from Application.sidecar.activity_service import activity_service
from Application.browser_core.manual_downloads import DIRECT_OPEN_REFUSED, native_download_target
from Application.sidecar.folder_open import open_path_in_front
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from Application.security.authentication.routes import current_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.client_access import authorize_managed_path, require_native_path
from Application.sidecar.session_store import get_active_session, get_session_target

router = APIRouter(prefix="/api/manual-download", tags=["manual-download"])
_ACTIVITY_PUBLISHED_IDS: set[int] = set()
_RECENT_DOWNLOAD_QUEUE: deque[dict[str, Any]] = deque(maxlen=100)
_RECENT_SOURCE_KEYS: set[str] = set()
_NEXT_RECENT_ID = 0
_USER_ACKS: dict[str, int] = {}


class ManualDownloadSaveRequest(BaseModel):
    target_path: str


class ManualDownloadAckRequest(BaseModel):
    up_to_id: int


class ManualDownloadPathRequest(BaseModel):
    target_path: str


def _get_active_browser_session() -> Optional[Any]:
    """Return the BrowserSession of the live downloader, or None."""
    info = get_active_session()
    if info is None:
        return None
    _, downloader = info
    return getattr(downloader, "_session", None)


def _gst_client() -> str:
    info = get_active_session()
    target = get_session_target(info[0]) if info else None
    return str(target[0]) if target else ""


def _income_tax_client() -> str:
    session = _get_income_tax_session()
    try:
        from Application.portal_session_targets import get_portal_session_target
        from Incometax.routes import _client_of_login
        key = get_portal_session_target(getattr(session, "login_id", "")) if session is not None else None
        return _client_of_login(key.owner_id) if key is not None else ""
    except Exception:
        return ""


def _can_see(user, client_id: str) -> bool:
    """Downloads follow the portal session's saved client; unbound sessions are Admin-only."""
    if str(getattr(user, "role", "") or "").casefold() == "admin":
        return True
    if not client_id:
        return False
    try:
        require_client_access(user, client_id)
        return True
    except HTTPException:
        return False


def _visible_session(user) -> Optional[Any]:
    bs = _get_active_browser_session()
    return bs if bs is not None and _can_see(user, _gst_client()) else None


def _get_income_tax_session() -> Optional[Any]:
    try:
        from Incometax.session import income_tax_login_manager
    except Exception:
        return None
    return getattr(income_tax_login_manager, "_session", None)


@router.get("/pending")
async def get_pending(user=Depends(current_user)) -> dict:
    """Return the currently pending user-initiated download, or {} if none.

    Frontend polls this on a short interval (~2 s) while the workspace is open.
    Empty dict means "no banner". Non-empty dict means "show banner".
    """
    bs = _visible_session(user)
    if bs is None:
        return {}
    pending = bs.get_pending_manual_download()
    if not pending:
        return {}
    temp_path = Path(str(pending.get("temp_path") or ""))
    size: Optional[int] = None
    if temp_path.exists():
        try:
            size = int(temp_path.stat().st_size)
        except Exception:
            size = None
    # Don't leak the full disk path to the frontend - only metadata it needs.
    return {
        "pending": True,
        "filename": str(pending.get("filename") or ""),
        "url": str(pending.get("url") or ""),
        "captured_at": str(pending.get("captured_at") or ""),
        "size": size,
    }


@router.get("/file")
async def get_file(user=Depends(current_user)) -> FileResponse:
    """Stream the captured temp file. Called from the banner's Save-As flow
    after the user has picked a destination via showSaveFilePicker().
    """
    bs = _visible_session(user)
    if bs is None:
        raise HTTPException(status_code=404, detail="No active browser session.")
    pending = bs.get_pending_manual_download()
    if not pending:
        raise HTTPException(status_code=404, detail="No pending manual download.")

    temp_path = Path(str(pending.get("temp_path") or ""))
    if not temp_path.exists():
        raise HTTPException(status_code=410, detail="Captured file no longer exists.")

    return FileResponse(
        path=str(temp_path),
        filename=str(pending.get("filename") or temp_path.name),
        media_type="application/octet-stream",
    )


@router.post("/save")
async def save_file(req: ManualDownloadSaveRequest, request: Request, user=Depends(current_user)) -> dict:
    """Copy the captured download to a user-selected native path."""
    require_native_path(request)
    bs = _visible_session(user)
    if bs is None:
        raise HTTPException(status_code=404, detail="No active browser session.")
    pending = bs.get_pending_manual_download()
    if not pending:
        raise HTTPException(status_code=404, detail="No pending manual download.")

    temp_path = Path(str(pending.get("temp_path") or ""))
    if not temp_path.exists():
        raise HTTPException(status_code=410, detail="Captured file no longer exists.")

    target_path = Path(str(req.target_path or "")).expanduser()
    if not str(target_path).strip():
        raise HTTPException(status_code=422, detail="Target path is required.")
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(temp_path, target_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not save file: {exc}") from exc

    bs.clear_pending_manual_download()
    return {"ok": True, "path": str(target_path)}


@router.post("/dismiss")
async def dismiss(user=Depends(current_user)) -> dict:
    """Clear the pending state. Called after a successful save OR when the user
    clicks the dismiss button on the banner.
    """
    bs = _visible_session(user)
    if bs is None:
        # Nothing to clear - return ok rather than error so the frontend can
        # always optimistically dismiss without checking session liveness.
        return {"ok": True}
    bs.clear_pending_manual_download()
    return {"ok": True}


# ── Auto-save toast flow ───────────────────────────────────────────────────


def _enqueue_recent_download(source: str, source_key: str, item: Mapping[str, Any], client_id: str = "") -> None:
    global _NEXT_RECENT_ID
    if not source_key:
        return
    dedupe_key = f"{source}:{source_key}"
    if dedupe_key in _RECENT_SOURCE_KEYS:
        return
    _RECENT_SOURCE_KEYS.add(dedupe_key)
    _NEXT_RECENT_ID += 1
    _RECENT_DOWNLOAD_QUEUE.append(
        {
            "id": _NEXT_RECENT_ID,
            "filename": str(item.get("filename") or Path(str(item.get("target_path") or "")).name or "download"),
            "target_path": str(item.get("target_path") or ""),
            "size": item.get("size"),
            "saved_at": str(item.get("saved_at") or ""),
            "status": str(item.get("status") or "saved"),
            "error": item.get("error"),
            "client_id": client_id,
            "trusted_download": item.get("trusted_download") is True,
            "file_identity": item.get("file_identity"),
        }
    )


def _drain_gst_recent_downloads() -> None:
    bs = _get_active_browser_session()
    if bs is None:
        return
    try:
        items = bs.get_recent_manual_downloads(since_id=0)
    except Exception:
        return
    max_source_id = 0
    client_id = _gst_client()
    for item in items:
        try:
            source_id = int(item.get("id", 0) or 0)
        except Exception:
            source_id = 0
        source_key = "|".join(
            [
                str(source_id),
                str(item.get("target_path") or ""),
                str(item.get("filename") or ""),
                str(item.get("size") or ""),
            ]
        )
        _enqueue_recent_download("gst", source_key, item, client_id)
        max_source_id = max(max_source_id, source_id)
    if max_source_id > 0:
        try:
            bs.ack_recent_manual_downloads(max_source_id)
        except Exception:
            pass


def _drain_income_tax_recent_downloads() -> None:
    session = _get_income_tax_session()
    if session is None:
        return
    try:
        from Incometax.manual_download_history import read_income_tax_manual_downloads

        items = read_income_tax_manual_downloads(session)
    except Exception:
        return
    client_id = _income_tax_client()
    for item in items:
        _enqueue_recent_download(
            "income_tax",
            item.source_key,
            {
                "filename": item.filename,
                "target_path": item.target_path,
                "size": item.size,
                "saved_at": item.saved_at,
                "status": item.status,
                "error": item.error,
                "trusted_download": getattr(item, "trusted_download", False),
                "file_identity": getattr(item, "file_identity", None),
            },
            client_id,
        )


def _drain_recent_download_sources() -> None:
    _drain_gst_recent_downloads()
    _drain_income_tax_recent_downloads()


def _direct_open_target(entry: Mapping[str, Any] | None) -> Path:
    if not entry or not entry.get("trusted_download") or entry.get("status") != "saved" or not entry.get("file_identity"):
        raise ValueError(DIRECT_OPEN_REFUSED)
    saved = Path(str(entry.get("target_path") or ""))
    return native_download_target(saved, entry["file_identity"])


def _open_download_file(entry: Mapping[str, Any] | None) -> None:
    path = _direct_open_target(entry)
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif os.uname().sysname == "Darwin":  # type: ignore[attr-defined]
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


async def _open_download_folder(path_value: str) -> None:
    raw = str(path_value or "").strip()
    if not raw:
        raise HTTPException(status_code=422, detail="target_path is required.")
    try:
        await run_in_threadpool(open_path_in_front, Path(raw), select_file=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="The download folder is unavailable.") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Could not open the download folder.") from exc


@router.get("/recent")
async def get_recent(since: int = 0, user=Depends(current_user)) -> dict:
    """Return auto-save events with id greater than ``since``.

    Frontend polls every 2s and passes the last seen id to drain the queue
    incrementally. GST and Income Tax sources share one route-level ID stream
    so the unchanged toast UI can consume both safely.
    """
    _drain_recent_download_sources()
    cutoff = max(int(since or 0), _USER_ACKS.get(str(user.user_id), 0))
    queue = list(_RECENT_DOWNLOAD_QUEUE)
    for item in queue:
        if "can_open" not in item:
            try:
                _direct_open_target(item)
            except ValueError:
                item["can_open"] = False
            else:
                item["can_open"] = True
        item_id = int(item.get("id", 0) or 0)
        if item_id <= 0 or item_id in _ACTIVITY_PUBLISHED_IDS:
            continue
        _ACTIVITY_PUBLISHED_IDS.add(item_id)
        failed = str(item.get("status") or "") == "failed"
        activity_service.publish(
            source_type="manual_download", source_job_id=str(item_id),
            title=str(item.get("filename") or "Manual download"),
            status="failed" if failed else "succeeded",
            message=str(
                item.get("error")
                or ("Save failed" if failed else f"Saved to {Path(str(item.get('target_path') or '')).parent}")
            ),
            percent=100, notify=True, client_id=str(item.get("client_id") or ""),
            open_file=(lambda entry=item: _open_download_file(entry)) if item["can_open"] else None,
            open_folder=None if failed else lambda path=str(item.get("target_path") or ""): _open_download_folder(path),
        )
    items = [item for item in queue if int(item.get("id", 0) or 0) > cutoff and _can_see(user, item.get("client_id", ""))]
    private_fields = {"client_id", "trusted_download", "file_identity"}
    return {"items": [{key: value for key, value in item.items() if key not in private_fields} for item in items]}


@router.post("/recent/ack")
async def ack_recent(req: ManualDownloadAckRequest, user=Depends(current_user)) -> dict:
    """Remember what this person has acknowledged; the bounded queue drops old entries itself."""
    key = str(user.user_id)
    _USER_ACKS[key] = max(_USER_ACKS.get(key, 0), int(req.up_to_id or 0))
    return {"ok": True}


async def _authorize_saved_path(request: Request, user, target_path: str, *, reveal: bool = False) -> Mapping[str, Any] | None:
    require_native_path(request)
    raw = str(target_path or "").strip()
    entry = next((item for item in reversed(_RECENT_DOWNLOAD_QUEUE) if item.get("target_path") == raw), None)
    if entry is not None and _can_see(user, str(entry.get("client_id") or "")):
        return entry
    from Application.sidecar.config import resolve_default_download_dir
    root = Path(resolve_default_download_dir())
    if await authorize_managed_path(user, raw, root) is None or (
        reveal and await authorize_managed_path(user, Path(raw).expanduser().parent, root) is None
    ):
        raise HTTPException(status_code=403, detail="This file is not one of your downloads.")
    return None


@router.post("/open")
async def open_saved_file(req: ManualDownloadPathRequest, request: Request, user=Depends(current_user)) -> dict:
    """OS-open a previously saved file (used by the toast's Open button)."""
    entry = await _authorize_saved_path(request, user, req.target_path)
    try:
        _open_download_file(entry)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Could not open the download.") from exc
    return {"ok": True}


@router.post("/reveal-in-folder")
async def reveal_in_folder(req: ManualDownloadPathRequest, request: Request, user=Depends(current_user)) -> dict:
    """Reveal a saved file from the download toast."""
    await _authorize_saved_path(request, user, req.target_path, reveal=True)
    await _open_download_folder(req.target_path)
    return {"ok": True}
