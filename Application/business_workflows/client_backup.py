"""Portable multi-client backup and restore workflow.

The archive is intentionally a corruption(!)-checked portable backup, not a
cryptographically signed authenticity system.  Passwords, when requested,
exist only in the embedded Clients workbook. Save safely. Protect it yourself!!!
"""
from __future__ import annotations
from Application.excel_metadata import save_export

import hashlib
import io
import json
import os
import shutil
import stat
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from sqlalchemy import select

from Application.credentials.database import Client, ClientLogin, ClientSegment, Segment
from Application.credentials.service import CredentialService
from Application.business_workflows.client_backup_records import ClientBackupError, restore_clients as _restore_clients
from Application.credentials.workbook_io import CLIENT_COLUMNS, _literal
from Application.processing.clients.folders import extract_gstin_from_folder, resolve_existing_folder_for_gstin

FORMAT_VERSION = "fulminate-client-backup-v0.0.2"
WORKBOOK_NAME = "Fulminate_Backup_Timeline.xlsx"
MANIFEST_NAME = "backup_manifest.json"
DOWNLOADS_ROOT = "Downloads"
MAX_ARCHIVE_ENTRIES = 100_000
MAX_ARCHIVE_BYTES = 10 * 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 20 * 1024 * 1024
MAX_PATH_DEPTH = 32


class ClientBackupCancelled(ClientBackupError):
    pass


@dataclass(frozen=True)
class BackupClient:
    client_id: str
    name: str
    mobile: str
    email: str
    segments: tuple[str, ...]
    folder_name: str
    folder_path: Path | None
    logins: tuple[ClientLogin, ...]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_child(base: Path, target: Path) -> Path:
    try:
        target.resolve().relative_to(base.resolve())
    except (OSError, ValueError) as exc:
        raise ClientBackupError("Backup path is outside Downloads.") from exc
    return target


def _folder_files(folder: Path) -> list[Path]:
    files: list[Path] = []
    for root, directories, names in os.walk(folder, followlinks=False):
        root_path = Path(root)
        if root_path.is_symlink():
            raise ClientBackupError(f"Links are not supported in backup folders: {root_path.name}")
        for directory in directories:
            if (root_path / directory).is_symlink():
                raise ClientBackupError(f"Links are not supported in backup folders: {directory}")
        for name in names:
            path = root_path / name
            from Application.downloads.index.backup_index import is_index_work_file
            if is_index_work_file(path):
                continue
            if path.is_symlink():
                raise ClientBackupError(f"Links are not supported in backup folders: {name}")
            if path.is_file():
                files.append(path)
    return files


def _clients(service: CredentialService, download_root: Path, client_ids: list[str]) -> list[BackupClient]:
    requested = list(dict.fromkeys(str(value).strip() for value in client_ids if str(value).strip()))
    if not requested:
        raise ClientBackupError("Select at least one client.")
    with service.database.session_factory() as session:
        records = list(session.scalars(select(Client).where(Client.client_id.in_(requested), Client.status == "active")).all())
        found = {item.client_id for item in records}
        if found != set(requested):
            raise ClientBackupError("One or more selected clients are unavailable.")
        result: list[BackupClient] = []
        for client in sorted(records, key=lambda item: (item.name.casefold(), item.client_id)):
            logins = tuple(session.scalars(select(ClientLogin).where(ClientLogin.client_id == client.client_id)).all())
            gst = next((item for item in logins if item.portal_type == "GST"), None)
            gstin = gst.identifier_value if gst else ""
            folder_name = resolve_existing_folder_for_gstin(download_root, gstin) if gstin else None
            folder = (download_root / folder_name).resolve() if folder_name else None
            if folder is not None and (not folder.is_dir() or not _safe_child(download_root, folder)):
                folder = None
            segments = tuple(session.scalars(select(Segment.display_name).join(ClientSegment).where(ClientSegment.client_id == client.client_id).order_by(Segment.display_name)).all())
            result.append(BackupClient(client.client_id, client.name, client.mobile, client.email, segments, folder_name or "", folder, logins))
    return result


def _folder_summary(client: BackupClient) -> dict[str, Any]:
    if client.folder_path is None:
        return {"status": "Folder not found", "files": [], "file_count": 0, "total_bytes": 0, "latest_modified": ""}
    files = _folder_files(client.folder_path)
    total = sum(path.stat().st_size for path in files)
    latest = max((path.stat().st_mtime for path in files), default=0)
    return {"status": "Empty folder" if not files else "Included", "files": files, "file_count": len(files), "total_bytes": total, "latest_modified": datetime.fromtimestamp(latest).isoformat(timespec="seconds") if latest else ""}


def _workbook(service: CredentialService, clients: list[BackupClient], summaries: dict[str, dict[str, Any]], include_passwords: bool, backup_id: str, created_at: str, mode: str) -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    client_sheet = book.active
    client_sheet.title = "Clients"
    client_sheet.append(CLIENT_COLUMNS + ("backup_id", "gstin_folder", "folder_status"))
    client_sheet.freeze_panes = "A2"
    for client in clients:
        by_portal = {item.portal_type: item for item in client.logins}
        def values(portal: str) -> tuple[str, str, str]:
            login = by_portal.get(portal)
            password = service.cipher.decrypt_password(login) if login and include_passwords else ""
            return (login.username if login else "", password, login.identifier_value if login else "")
        gst, income_tax, tds = values("GST"), values("IT"), values("TDS")
        row = (client.client_id, client.name, client.mobile, client.email, gst[0], gst[1], gst[2], income_tax[0], income_tax[1], income_tax[2], tds[0], tds[1], tds[2], ", ".join(client.segments), backup_id, client.folder_name, summaries[client.client_id]["status"])
        client_sheet.append([""] * len(row))
        for column, value in enumerate(row, start=1):
            _literal(client_sheet.cell(client_sheet.max_row, column), value)
    summary = book.create_sheet("Folder Summary")
    summary.append(("client_id", "Name", "folder_name", "relative_path", "status", "file_count", "total_bytes", "latest_modified"))
    for client in clients:
        item = summaries[client.client_id]
        row = (client.client_id, client.name, client.folder_name, f"{DOWNLOADS_ROOT}/{client.folder_name}" if client.folder_name else "", item["status"], item["file_count"], item["total_bytes"], item["latest_modified"])
        summary.append([""] * len(row))
        for column, value in enumerate(row, start=1): _literal(summary.cell(summary.max_row, column), value)
    manifest = book.create_sheet("Restore Manifest")
    for row in (("backup_id", backup_id), ("format_version", FORMAT_VERSION), ("created_at", created_at), ("mode", mode), ("passwords_included", str(include_passwords).lower()), ("integrity", "SHA-256 verifies accidental corruption; it does not authenticate the archive."), ("restore", "Verify before restore. Folder conflicts use stop, merge, or overwrite.")):
        manifest.append(row)
    output = io.BytesIO(); save_export(book, output, 'backup', names=(c.name for c in clients)); book.close()
    return output.getvalue()


def build_backup(
    service: CredentialService,
    download_root: Path,
    client_ids: list[str],
    *,
    include_passwords: bool,
    mode: str,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[bytes, str, dict[str, Any]]:
    if mode not in {"excel", "folder"}:
        raise ClientBackupError("Unsupported backup mode.")
    clients = _clients(service, Path(download_root).resolve(), client_ids)
    def check_cancelled() -> None:
        if cancel_check and cancel_check():
            raise ClientBackupCancelled("Backup stopped.")

    summaries: dict[str, dict[str, Any]] = {}
    for index, client in enumerate(clients, start=1):
        check_cancelled()
        if progress_callback and mode == "excel":
            progress_callback(index - 1, len(clients), client.name)
        summaries[client.client_id] = _folder_summary(client)
    if progress_callback and mode == "excel" and clients:
        progress_callback(len(clients), len(clients), clients[-1].name)
    backup_id, created_at = uuid.uuid4().hex, datetime.now().isoformat(timespec="seconds")
    workbook = _workbook(service, clients, summaries, include_passwords, backup_id, created_at, mode)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    if mode == "excel":
        return workbook, f"Fulminate_Backup_Timeline_{timestamp}.xlsx", {"backup_id": backup_id, "client_count": len(clients), "mode": mode}
    manifest: dict[str, Any] = {"format_version": FORMAT_VERSION, "backup_id": backup_id, "created_at": created_at, "mode": mode, "passwords_included": include_passwords, "workbook": {"name": WORKBOOK_NAME, "sha256": _sha256_bytes(workbook)}, "clients": []}
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=8) as archive:
        archive.writestr(WORKBOOK_NAME, workbook)
        for index, client in enumerate(clients, start=1):
            check_cancelled()
            if progress_callback:
                progress_callback(index, len(clients), client.name)
            item = summaries[client.client_id]
            folder_manifest = {"client_id": client.client_id, "name": client.name, "segments": list(client.segments), "folder_name": client.folder_name, "status": item["status"], "file_count": item["file_count"], "total_bytes": item["total_bytes"], "files": []}
            if client.folder_path is not None:
                archive.writestr(f"{DOWNLOADS_ROOT}/{client.folder_name}/", b"")
                for path in item["files"]:
                    check_cancelled()
                    relative = path.relative_to(client.folder_path)
                    arcname = PurePosixPath(DOWNLOADS_ROOT, client.folder_name, relative.as_posix()).as_posix()
                    from Application.downloads.index.backup_index import write_index_backup_if_needed
                    metadata = write_index_backup_if_needed(archive, path, arcname)
                    if metadata is None:
                        archive.write(path, arcname)
                        metadata = {"bytes": path.stat().st_size, "sha256": _sha256_file(path)}
                    folder_manifest["files"].append({"path": relative.as_posix(), **metadata})
            manifest["clients"].append(folder_manifest)
        archive.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2, sort_keys=True))
        archive.comment = f"Fulminate Backup Timeline\nFormat: v0.0.2 | Created: {created_at}\nClients: {len(clients)} | Workbook: {WORKBOOK_NAME}\nVerify: {MANIFEST_NAME} before restore\nPasswords: {'included' if include_passwords else 'not included'}".encode("utf-8")
    return output.getvalue(), f"Fulminate_Backup_Timeline_{timestamp}.zip", {"backup_id": backup_id, "client_count": len(clients), "mode": mode}


def inspect_archive(path: Path) -> dict[str, Any]:
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() != ".zip": raise ClientBackupError("Select a Fulminate backup ZIP.")
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES or sum(item.file_size for item in infos) > MAX_ARCHIVE_BYTES: raise ClientBackupError("Backup exceeds safe restore limits.")
        if any(stat.S_ISLNK(item.external_attr >> 16) for item in infos): raise ClientBackupError("Backup links are not supported.")
        if MANIFEST_NAME not in archive.namelist() or WORKBOOK_NAME not in archive.namelist(): raise ClientBackupError("This is not a Fulminate Backup Timeline archive.")
        if archive.getinfo(MANIFEST_NAME).file_size > MAX_MANIFEST_BYTES: raise ClientBackupError("Backup manifest is too large.")
        with archive.open(MANIFEST_NAME) as stream:
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES: raise ClientBackupError("Backup manifest is too large.")
        manifest = json.loads(raw.decode("utf-8"))
        if manifest.get("format_version") != FORMAT_VERSION: raise ClientBackupError("Unsupported backup format.")
        if _sha256_bytes(archive.read(WORKBOOK_NAME)) != manifest.get("workbook", {}).get("sha256"): raise ClientBackupError("Backup workbook integrity check failed.")
        for client in manifest.get("clients", []):
            folder = str(client.get("folder_name") or "")
            for item in client.get("files", []):
                rel = PurePosixPath(str(item.get("path") or ""))
                if not folder or rel.is_absolute() or ".." in rel.parts or len(rel.parts) > MAX_PATH_DEPTH: raise ClientBackupError("Backup contains an unsafe path.")
                name = PurePosixPath(DOWNLOADS_ROOT, folder, rel).as_posix()
                try: payload = archive.read(name)
                except KeyError as exc: raise ClientBackupError("Backup payload is incomplete.") from exc
                if _sha256_bytes(payload) != item.get("sha256"): raise ClientBackupError("Backup file integrity check failed.")
    return {"backup_id": manifest["backup_id"], "client_count": len(manifest.get("clients", [])), "passwords_included": bool(manifest.get("passwords_included")), "clients": [{"client_id": item.get("client_id"), "name": item.get("name"), "folder_name": item.get("folder_name"), "status": item.get("status")} for item in manifest.get("clients", [])]}


def _restore_target(download_root: Path, archived_folder: str) -> Path:
    if not archived_folder or Path(archived_folder).name != archived_folder:
        raise ClientBackupError("Backup contains an unsafe client folder name.")
    gstin = extract_gstin_from_folder(archived_folder)
    candidates = [item.name for item in download_root.iterdir() if item.is_dir() and extract_gstin_from_folder(item.name) == gstin] if gstin and download_root.exists() else []
    exact = next((name for name in candidates if name.upper() == gstin), None)
    if exact:
        return _safe_child(download_root, download_root / exact)
    if len(candidates) > 1:
        raise ClientBackupError(f"Multiple existing folders match {gstin}. Resolve them before restoring this client.")
    return _safe_child(download_root, download_root / (candidates[0] if candidates else archived_folder))


def restore_archive(
    service: CredentialService,
    archive_path: Path,
    download_root: Path,
    *,
    collision_policy: str,
    update_credentials: bool,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    info = inspect_archive(archive_path)
    if update_credentials and not info["passwords_included"]: raise ClientBackupError("This backup does not contain passwords.")
    policy = str(collision_policy or "stop").lower()
    if policy not in {"stop", "merge", "overwrite"}: raise ClientBackupError("Unsupported restore collision policy.")
    root = Path(download_root).resolve(); root.mkdir(parents=True, exist_ok=True)
    def check_cancelled() -> None:
        if cancel_check and cancel_check():
            raise ClientBackupCancelled("Restore stopped.")
    with zipfile.ZipFile(archive_path) as archive:
        with archive.open(MANIFEST_NAME) as stream:
            raw_manifest = stream.read(MAX_MANIFEST_BYTES + 1)
        if len(raw_manifest) > MAX_MANIFEST_BYTES: raise ClientBackupError("Backup manifest is too large.")
        manifest = json.loads(raw_manifest.decode("utf-8"))
        targets = [(item, _restore_target(root, str(item.get("folder_name") or ""))) for item in manifest["clients"] if str(item.get("folder_name") or "")]
        if policy == "stop" and any(target.exists() for _item, target in targets):
            raise ClientBackupError("A target client folder already exists. Choose merge or overwrite.")
        stage = Path(tempfile.mkdtemp(prefix=".client_backup_restore_", dir=root))
        preserve_stage = False
        restored = 0
        replacements: list[tuple[Path, Path]] = []
        try:
            for index, (item, target) in enumerate(targets, start=1):
                check_cancelled()
                if progress_callback:
                    progress_callback(index - 1, len(targets), str(item.get("name") or item.get("folder_name") or "Client"))
                folder = str(item["folder_name"]); staged = stage / folder
                for file_item in item.get("files", []):
                    check_cancelled()
                    rel = Path(str(file_item["path"]))
                    output = _safe_child(staged, staged / rel); output.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(PurePosixPath(DOWNLOADS_ROOT, folder, rel.as_posix()).as_posix()) as source, output.open("wb") as destination: shutil.copyfileobj(source, destination)
                if not staged.exists(): staged.mkdir(parents=True, exist_ok=True)
                if not target.exists(): shutil.move(str(staged), str(target))
                elif policy == "overwrite":
                    previous = Path(tempfile.mkdtemp(prefix=".previous_", dir=stage)) / "original"
                    os.replace(target, previous)
                    replacements.append((target, previous))
                    os.replace(staged, target)
                else:
                    for file_path in staged.rglob("*"):
                        if file_path.is_file():
                            destination = _safe_child(target, target / file_path.relative_to(staged))
                            if not destination.exists(): destination.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(file_path, destination)
                restored += 1
                if progress_callback:
                    progress_callback(index, len(targets), str(item.get("name") or item.get("folder_name") or "Client"))
            check_cancelled()
            result = {**info, "restored_folders": restored, "collision_policy": policy}
            result.update(_restore_clients(service, archive.read(WORKBOOK_NAME), {item["client_id"] for item in info["clients"]}, update_credentials,
                {item["client_id"]: item["segments"] for item in manifest["clients"] if "segments" in item}))
            return result
        except BaseException:
            # TODO: Cover partial client restores on failure and cancellation with tests
            # before extending rollback to new folders, merged files, and saved client records.
            for target, previous in reversed(replacements):
                try:
                    if target.exists():
                        shutil.rmtree(target)
                    os.replace(previous, target)
                except OSError:
                    preserve_stage = True
            if preserve_stage:
                raise ClientBackupError("Restore failed and an original folder could not be put back. It has been preserved in the restore staging directory.") from None
            raise
        finally:
            if not preserve_stage:
                shutil.rmtree(stage, ignore_errors=True)
