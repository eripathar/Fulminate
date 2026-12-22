"""The single place for human client-access checks.


- Client data: any user granted the client (Admins: every client).
- Things a person starts (jobs, tasks, downloads, schedules): the starter or an Admin,
  and only while that person still has access to the client.
- Caller-typed server paths: host desktop only. Uploads and server-issued
  references use their own bindings instead.
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from loguru import logger

from Application.security.authorization.service import require_client_access
from Application.sidecar.reco_coordination import RecoClientIdentityError, reco_job_manager

NOT_FOUND = "The requested item was not found."


def _is_admin(user) -> bool:
    return str(getattr(user, "role", "") or "").strip().casefold() == "admin"


async def authorize_client(user, client_id: str) -> str:
    """Raise 403 unless the signed-in user may access this saved client."""
    value = str(client_id or "").strip()
    if not value:
        raise HTTPException(422, "Select a saved client.")
    await asyncio.to_thread(require_client_access, user, value)
    return value


def validate_folder_path(base_dir: Path, folder: str) -> None:
    root = base_dir.expanduser().resolve()
    target = root / folder
    if target.is_symlink() or target.is_junction() or target.resolve().parent != root:
        raise HTTPException(422, "Select a client folder inside the downloads directory.")


async def authorize_folder(user, folder: str, root: Path | None = None, gstin: str = "") -> str:
    """Resolve a client folder to one saved active client, check the grant and return its client ID."""
    value = str(folder or "").strip()
    if not value or value in {".", ".."} or "/" in value or "\\" in value or Path(value).name != value:
        raise HTTPException(422, "Select a valid saved client folder.")
    if gstin:
        from Application.processing.clients.folders import extract_gstin_from_folder
        if extract_gstin_from_folder(value).upper() != str(gstin).strip().upper():
            raise HTTPException(422, "The selected folder does not match the client.")
    try:
        client_id, _ = await reco_job_manager._resolve_client_identity(value)
    except RecoClientIdentityError as exc:
        raise HTTPException(422, "The folder must match exactly one saved active client.") from exc
    await asyncio.to_thread(require_client_access, user, client_id)
    if root is not None:
        validate_folder_path(root, value)
    return client_id


def _below_root(base: Path, target: Path) -> Path | None:
    """The target relative to the root, also when it reaches the root through another
    name (a network share or mapped drive pointing at the same folder)."""
    if target != base and base in target.parents:
        return target.relative_to(base)
    for parent in target.parents:
        try:
            if os.path.samefile(parent, base):
                return target.relative_to(parent)
        except (OSError, ValueError):
            continue
    return None


async def authorize_managed_path(user, path: str | Path, root: Path) -> str | None:
    """Check the client that owns a path below the Downloads root.

    Returns the owning client ID, or None when the path is outside the root. Callers
    decide what an outside path means (normally: host desktop only, see require_native_path).
    """
    base = Path(root).expanduser().resolve()
    target = Path(str(path or "")).expanduser().resolve()
    relative = _below_root(base, target)
    if relative is None:
        return None
    return await authorize_folder(user, relative.parts[0], base)


def require_owned(user, record: Mapping[str, Any] | None, *, owner_key: str = "owner",
                  client_key: str = "client_id", not_found: str = NOT_FOUND) -> Mapping[str, Any]:
    """Allow the starter or an Admin, and only while they can still access the record's client."""
    if record is None:
        raise HTTPException(404, not_found)
    owner = str(record.get(owner_key) or "")
    user_id = str(getattr(user, "user_id", "") or "")
    if not _is_admin(user) and (not owner or owner != user_id):
        raise HTTPException(404, not_found)
    # By design: access is rechecked on every request and at every step boundary.
    # A step already running finishes; anything after it (viewing the result,
    # answering, approving, retrying, the next step or scheduled run) needs current access.
    client_id = str(record.get(client_key) or "")
    if client_id:
        require_client_access(user, client_id)
    if _is_admin(user) and owner and owner != user_id:
        logger.info("Admin {} accessed work started by user {}.", user_id, owner)
    return record


async def authorize_owned(user, record: Mapping[str, Any] | None, **kwargs) -> Mapping[str, Any]:
    return await asyncio.to_thread(require_owned, user, record, **kwargs)


def require_session(user, session_id: str) -> str:
    """Check the saved client bound to a GST portal session; returns its client ID ("" for Admin-only unbound sessions)."""
    from Application.sidecar.session_store import get_session_target

    target = get_session_target(str(session_id or ""))
    if target is None:
        if _is_admin(user):
            return ""
        raise HTTPException(403, "This session is not bound to a saved client.")
    require_client_access(user, target[0])
    return target[0]


async def authorize_session(user, session_id: str) -> str:
    return await asyncio.to_thread(require_session, user, session_id)


def require_native_path(request: Request) -> None:
    """Caller-typed server paths are allowed only from the host desktop."""
    from Application.sidecar.security import is_host_desktop_request

    if not is_host_desktop_request(request):
        raise HTTPException(403, "Choosing files by path is available only in Fulminate on the host PC. Upload the file instead.")


def require_default_root(request: Request, base_dir: object) -> None:
    """A caller-supplied Downloads root other than the configured one is a typed server path."""
    raw = str(base_dir or "").strip()
    if not raw:
        return
    from Application.sidecar.config import resolve_default_download_dir
    try:
        same = Path(raw).expanduser().resolve() == Path(resolve_default_download_dir()).expanduser().resolve()
    except (OSError, ValueError):
        same = False
    if not same:
        require_native_path(request)


async def authorize_typed_paths(request: Request, user, paths) -> None:
    """Routes that only take typed paths: host desktop only, and any file in a client folder
    under Downloads still needs that client's grant. Shared utility folders under Downloads
    (no GSTIN prefix, e.g. PDFdecrypt) stay usable."""
    require_native_path(request)
    from Application.processing.clients.folders import extract_gstin_from_folder
    from Application.sidecar.config import resolve_default_download_dir
    base = Path(resolve_default_download_dir()).expanduser().resolve()
    for raw in paths:
        if not str(raw or "").strip():
            continue
        relative = _below_root(base, Path(str(raw)).expanduser().resolve())
        if relative is not None and extract_gstin_from_folder(relative.parts[0]):
            await authorize_folder(user, relative.parts[0], base)


async def authorize_input_paths(request: Request, user, paths, root: Path) -> None:
    """Every input below Downloads needs its owning client's grant; any other path is host-desktop only."""
    for raw in paths:
        if not str(raw or "").strip():
            continue
        if await authorize_managed_path(user, raw, root) is None:
            require_native_path(request)


STAGING_GONE = "These imported return files are no longer available. Import them again."


async def authorize_run_inputs(request: Request, user, paths, root: Path, client_id: str) -> None:
    """Inputs for a Reco or Conso run. Returns imported "for this run" stay in a server-issued
    staging folder (L6): every caller may use them, but only for their own client and by the
    person who imported them or an Admin. Other inputs follow authorize_input_paths."""
    from Application.sidecar.return_import_runtime import staging_reference

    typed = []
    for raw in paths:
        staged = staging_reference(raw) if str(raw or "").strip() else None
        if staged is None:
            typed.append(raw)
        elif staged[0] != client_id or (staged[1] != str(getattr(user, "user_id", "") or "") and not _is_admin(user)):
            raise HTTPException(410, STAGING_GONE)
    await authorize_input_paths(request, user, typed, root)
