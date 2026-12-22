from __future__ import annotations

from Application.storage_paths import app_data_root

import asyncio
import os
import stat
from pathlib import Path

from fastapi import HTTPException, Request

from Application.processing.clients.identity import resolve_client_identity
from Application.processing.clients.folders import build_folder_map_by_gstin, is_valid_gstin
from Application.notices.client_notice_repository import ClientNoticeRepository
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.temp_cleanup import temp_directory
from Application.tool_runtime.client_directory import ClientDirectory, ClientResolutionError, DirectoryClient


async def export_client_name(client_id: str, client: DirectoryClient | None = None) -> str:
    """Resolve the selected client's trade or legal name for workbook exports."""
    try:
        client = client or await ClientDirectory().by_id(client_id)
    except ClientResolutionError:
        return ""
    downloads = resolve_default_download_dir(resolve_app_root())
    identity = await asyncio.to_thread(resolve_client_identity, downloads, gstin=client.gstin)
    from Application.excel_metadata import company_name
    return company_name(identity.trade_name, identity.legal_name) or client.name


async def resolve_notice_root(client_id: str) -> Path:
    try:
        client = await ClientDirectory().by_id(client_id)
    except ClientResolutionError as exc:
        raise HTTPException(status_code=404, detail="Saved client was not found.") from exc
    downloads = resolve_default_download_dir(resolve_app_root())
    identity = resolve_client_identity(downloads, gstin=client.gstin)
    folder = identity.gstin_folder or client.gstin
    return (downloads / folder / "Notices").resolve()


def resolve_notice_root_sync(client_id: str, app_root: str | Path | None = None) -> Path:
    client = ClientDirectory().by_id_sync(client_id)
    downloads = resolve_default_download_dir(resolve_app_root(app_root))
    identity = resolve_client_identity(downloads, gstin=client.gstin)
    folder = identity.gstin_folder or client.gstin
    return (downloads / folder / "Notices").resolve()


def create_client_notice_repository(app_root: str | Path | None = None) -> ClientNoticeRepository:
    resolved_root = resolve_app_root(app_root)
    legacy_root = app_data_root(resolved_root) / "notices" / "state-v2"
    return ClientNoticeRepository(
        lambda client_id: resolve_notice_root_sync(client_id, resolved_root) / "state-v2.json",
        legacy_root=legacy_root,
        lock_root=temp_directory("notice-locks", resolved_root),
    )


def upcoming_notice_paths(clients: tuple[DirectoryClient, ...]) -> dict[str, Path]:
    if not clients:
        return {}
    downloads = resolve_default_download_dir(resolve_app_root()).resolve()
    folders = build_folder_map_by_gstin(downloads)
    paths = {}
    for client in clients:
        gstin = client.gstin.strip().upper()
        if not client.gst_login_id or not is_valid_gstin(gstin):
            continue
        paths[client.client_id] = downloads / folders.get(gstin, gstin) / "Notices" / "state-v2.json"
    return paths


def reject_request_controlled_notice_root(request: Request) -> None:
    if "base_dir" in request.query_params:
        raise HTTPException(status_code=422, detail="Notices paths are derived from the saved client.")


def _has_reparse_or_symlink(root: Path, target: Path) -> bool:
    relative = target.relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return False
        if stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400):
            return True
    return False


def resolve_open_target(root: Path, raw_path: str, *, allow_directory: bool = True) -> Path:
    raw = Path(str(raw_path or ""))
    if raw.is_absolute() or any(part == ".." for part in raw.parts):
        raise HTTPException(status_code=403, detail="Only relative paths inside the Notices folder are allowed.")
    candidate = root / raw
    if _has_reparse_or_symlink(root, candidate):
        raise HTTPException(status_code=403, detail="Linked paths cannot be opened from Notices.")
    target = candidate.resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Path is outside the selected client's Notices directory.") from exc
    if not target.exists():
        raise HTTPException(status_code=404, detail="The selected notice path does not exist.")
    if target.is_dir():
        if allow_directory:
            return target
        raise HTTPException(status_code=403, detail="A verified PDF is required.")
    if not target.is_file() or target.suffix.casefold() != ".pdf":
        raise HTTPException(status_code=403, detail="Only verified PDF files can be opened directly.")
    try:
        with target.open("rb") as stream:
            signature = stream.read(5)
        if signature != b"%PDF-":
            raise HTTPException(status_code=403, detail="The selected file is not a valid PDF.")
    except OSError as exc:
        raise HTTPException(status_code=409, detail="The selected PDF could not be verified.") from exc
    return target


def open_target_path(target: Path) -> None:
    if os.name == "nt":
        os.startfile(str(target))  # type: ignore[attr-defined]
        return
    import subprocess
    subprocess.Popen(["xdg-open", str(target)])
