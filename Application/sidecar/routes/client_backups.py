import asyncio
import secrets
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
from fastapi import APIRouter, Body, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from loguru import logger

from Application.business_workflows.client_backup import ClientBackupCancelled, ClientBackupError, build_backup, inspect_archive, restore_archive
from Application.credentials.service import CredentialService, get_credential_service
from Application.credentials.workbook_io import save_workbook_bytes
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.security import CallerIdentity, require_scope
from Application.security.authentication.routes import admin_user, request_user

router = APIRouter(tags=["client-backups"], dependencies=[Depends(admin_user)])
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
from Application.storage_paths import processing_temp, private_directory
def _backup_root() -> Path:
    return processing_temp("client-backups")


class BackupUploadStaging:
    def __init__(self) -> None:
        self.root = _backup_root() / "uploads"
        self.paths: dict[str, tuple[Path, str]] = {}

    async def stage(self, file: UploadFile) -> dict[str, str]:
        filename = Path(file.filename or "backup.zip").name
        if Path(filename).suffix.lower() != ".zip":
            raise ClientBackupError("Upload a Fulminate backup ZIP. Excel files use Manage Clients > Import.")
        private_directory(self.root)
        staging_id = secrets.token_hex(16)
        path = self.root / f"{staging_id}.zip"
        total = 0
        try:
            with path.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES: raise ClientBackupError("Backup upload exceeds the 2 GB browser limit.")
                    output.write(chunk)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        self.paths[staging_id] = (path, filename)
        return {"staging_id": staging_id, "filename": filename}

    def resolve(self, staging_id: str) -> Path:
        record = self.paths.get(str(staging_id))
        if record is None or not record[0].is_file(): raise ClientBackupError("Backup upload has expired. Upload it again.")
        return record[0]

    def remove(self, staging_id: str) -> None:
        record = self.paths.pop(str(staging_id), None)
        if record: record[0].unlink(missing_ok=True)


backup_uploads = BackupUploadStaging()


@dataclass
class BackupJob:
    job_id: str
    action: str
    total_clients: int
    cancel_event: threading.Event = field(default_factory=threading.Event)
    status: str = "queued"
    completed_clients: int = 0
    current_client: str = ""
    message: str = "Preparing backup..."
    error: str = ""
    output_path: Path | None = None
    filename: str = ""
    task: asyncio.Task[None] | None = None
    includes_passwords: bool = False


_BACKUP_JOBS: dict[str, BackupJob] = {}



def _cleanup_job_staging(job_id: str) -> None:
    from Application.storage_cleanup import remove_tree
    if Path(job_id).name != job_id or job_id in {".", ".."}:
        return
    root = _backup_root() / "jobs"
    directory = root / job_id
    remove_tree(directory, boundary=root, ignore_errors=True)
    _BACKUP_JOBS.pop(job_id, None)


class BackupDownloadResponse(FileResponse):
    async def __call__(self, scope, receive, send):
        cleanup, self.background = self.background, None
        try:
            await super().__call__(scope, receive, send)
        finally:
            if cleanup is not None:
                with anyio.CancelScope(shield=True):
                    await cleanup()


def _job_response(job: BackupJob) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        "status": job.status,
        "message": job.message,
        "completed_clients": job.completed_clients,
        "total_clients": job.total_clients,
        "current_client": job.current_client,
        "error": job.error,
    }


def _job_progress(job: BackupJob, completed: int, total: int, client_name: str) -> None:
    job.completed_clients = completed
    job.total_clients = total
    job.current_client = client_name
    verb = "Backing up" if job.action == "backup" else "Restoring"
    job.message = f"{verb} {completed} of {total} · {client_name}\nAll pairs: {completed} / {total}"


def _assert_destination_available(target: Path) -> None:
    if target.exists():
        raise ClientBackupError("The backup destination already exists. Choose another filename.")


def _job_destination(job: BackupJob, destination: str, filename: str) -> Path:
    if destination:
        target = Path(destination).expanduser().resolve()
        _assert_destination_available(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        return target
    root = _backup_root() / "jobs" / job.job_id
    root.mkdir(parents=True, exist_ok=True)
    return root / filename


async def _run_backup_job(job: BackupJob, service: CredentialService, payload: dict) -> None:
    destination = str(payload.get("destination_path", ""))
    mode = str(payload.get("mode", "folder"))
    try:
        job.status = "running"
        data, filename, _summary = await asyncio.to_thread(
            build_backup,
            service,
            resolve_default_download_dir(resolve_app_root()),
            list(payload.get("client_ids", [])),
            include_passwords=payload.get("include_passwords") is True,
            mode=mode,
            progress_callback=lambda completed, total, name: _job_progress(job, completed, total, name),
            cancel_check=job.cancel_event.is_set,
        )
        if job.cancel_event.is_set():
            raise ClientBackupCancelled("Backup stopped.")
        target = _job_destination(job, destination, filename)
        temporary = target.with_name(f".{target.name}.{job.job_id}.part")
        try:
            temporary.write_bytes(data)
            if job.cancel_event.is_set():
                raise ClientBackupCancelled("Backup stopped.")
            temporary.replace(target)
            job.output_path = target
        finally:
            temporary.unlink(missing_ok=True)
        job.filename, job.status = filename, "succeeded"
        job.message = f"Backup complete · {job.total_clients} clients\nAll pairs: {job.total_clients} / {job.total_clients}"
    except ClientBackupCancelled:
        job.status, job.message = "cancelled", "Backup stopped. Incomplete backup deleted."
    except Exception as exc:
        job.status, job.error, job.message = "failed", str(exc) or "Backup failed.", "Backup failed."


async def _run_restore_job(job: BackupJob, service: CredentialService, payload: dict) -> None:
    try:
        job.status = "running"
        result = await asyncio.to_thread(
            restore_archive,
            service,
            _source(payload),
            resolve_default_download_dir(resolve_app_root()),
            collision_policy=str(payload.get("collision_policy", "stop")),
            update_credentials=payload.get("update_credentials") is True,
            progress_callback=lambda completed, total, name: _job_progress(job, completed, total, name),
            cancel_check=job.cancel_event.is_set,
        )
        job.status = "succeeded"
        job.message = (f"Restore complete · {result['restored_folders']} folders; {result['clients_created']} clients added.\n"
                       f"Portal logins restored: {result['credential_updates']}; skipped: {result['credential_skipped']}.")
    except ClientBackupCancelled:
        job.status, job.message = "cancelled", "Restore stopped. Temporary restore files deleted."
    except Exception as exc:
        job.status, job.error, job.message = "failed", str(exc) or "Restore failed.", "Restore failed."
    finally:
        if payload.get("staging_id"):
            backup_uploads.remove(str(payload["staging_id"]))


def _error(exc: Exception) -> None:
    if isinstance(exc, (ClientBackupError, ValueError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.exception("Client backup operation failed: {}", type(exc).__name__)
    raise HTTPException(status_code=500, detail="CLIENT_BACKUP_OPERATION_FAILED") from exc


def _response(data: bytes, filename: str, media_type: str) -> Response:
    return Response(content=data, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


def _source(payload: dict) -> Path:
    staging_id = str(payload.get("staging_id", ""))
    return backup_uploads.resolve(staging_id) if staging_id else Path(str(payload.get("source_path", "")))


@router.post("/client-backups/uploads")
async def upload_backup(file: UploadFile = File(...), _caller: CallerIdentity = Depends(require_scope("clients:manage"))) -> dict:
    try: return await backup_uploads.stage(file)
    except Exception as exc: _error(exc)


@router.delete("/client-backups/uploads/{staging_id}", status_code=204)
def remove_upload(staging_id: str, _caller: CallerIdentity = Depends(require_scope("clients:manage"))) -> Response:
    backup_uploads.remove(staging_id)
    return Response(status_code=204)


@router.post("/client-backups/preview")
def preview(payload: dict = Body(...), _caller: CallerIdentity = Depends(require_scope("clients:manage")), service: CredentialService = Depends(get_credential_service)) -> dict:
    try:
        _data, _filename, summary = build_backup(service, resolve_default_download_dir(resolve_app_root()), list(payload.get("client_ids", [])), include_passwords=False, mode="excel")
        return summary
    except Exception as exc: _error(exc)


@router.post("/client-backups/create", response_model=None)
def create(request: Request, payload: dict = Body(...), _caller: CallerIdentity = Depends(require_scope("clients:manage")), service: CredentialService = Depends(get_credential_service)):
    if payload.get("include_passwords") is True:
        admin_user(request_user(request))
    try:
        include_passwords = payload.get("include_passwords") is True
        if include_passwords and payload.get("confirmed") is not True: raise ClientBackupError("Confirm plaintext password backup before continuing.")
        mode = str(payload.get("mode", "folder"))
        data, filename, summary = build_backup(service, resolve_default_download_dir(resolve_app_root()), list(payload.get("client_ids", [])), include_passwords=include_passwords, mode=mode)
        destination = str(payload.get("destination_path", ""))
        if destination:
            saved = save_workbook_bytes(data, Path(destination)) if mode == "excel" else _save_zip(data, Path(destination))
            return {"saved": True, "filename": saved.name, **summary}
        return _response(data, filename, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if mode == "excel" else "application/zip")
    except Exception as exc: _error(exc)


def _save_zip(data: bytes, destination: Path) -> Path:
    target = Path(destination).expanduser().resolve()
    if target.suffix.lower() != ".zip": raise ClientBackupError("Backup archive must use a .zip filename.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        temporary.write_bytes(data); temporary.replace(target)
    finally: temporary.unlink(missing_ok=True)
    return target


@router.post("/client-backups/jobs", status_code=202)
async def start_job(request: Request, payload: dict = Body(...), _caller: CallerIdentity = Depends(require_scope("clients:manage")), service: CredentialService = Depends(get_credential_service)) -> dict:
    action = str(payload.get("action", "backup"))
    if action not in {"backup", "restore"}:
        raise HTTPException(status_code=400, detail="Unsupported backup job action.")
    if action == "backup":
        if payload.get("include_passwords") is True:
            admin_user(request_user(request))
        if payload.get("include_passwords") is True and payload.get("confirmed") is not True:
            raise HTTPException(status_code=400, detail="Confirm plaintext password backup before continuing.")
        total = len({str(item).strip() for item in payload.get("client_ids", []) if str(item).strip()})
        if not total:
            raise HTTPException(status_code=400, detail="Select at least one client.")
    else:
        try:
            total = int(inspect_archive(_source(payload))["client_count"])
        except Exception as exc:
            _error(exc)
    if any(job.status in {"queued", "running", "cancelling"} for job in _BACKUP_JOBS.values()):
        raise HTTPException(status_code=409, detail="A backup or restore is already running.")
    job = BackupJob(job_id=uuid.uuid4().hex, action=action, total_clients=total, message=f"Preparing {action}...", includes_passwords=action == "backup" and payload.get("include_passwords") is True)
    _BACKUP_JOBS[job.job_id] = job
    job.task = asyncio.create_task(_run_backup_job(job, service, payload) if action == "backup" else _run_restore_job(job, service, payload))
    return _job_response(job)


@router.get("/client-backups/jobs/{job_id}")
def job_status(job_id: str, _caller: CallerIdentity = Depends(require_scope("clients:manage"))) -> dict:
    job = _BACKUP_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Backup job not found.")
    return _job_response(job)


@router.post("/client-backups/jobs/{job_id}/stop")
def stop_job(job_id: str, _caller: CallerIdentity = Depends(require_scope("clients:manage"))) -> dict:
    job = _BACKUP_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Backup job not found.")
    if job.status in {"queued", "running"}:
        job.cancel_event.set()
        job.status, job.message = "cancelling", "Stopping backup..."
    return _job_response(job)


@router.get("/client-backups/jobs/{job_id}/download")
def download_job(job_id: str, request: Request, _caller: CallerIdentity = Depends(require_scope("clients:manage"))) -> FileResponse:
    job = _BACKUP_JOBS.get(job_id)
    if job is not None and job.includes_passwords:
        admin_user(request_user(request))
    if job is None or job.status != "succeeded" or job.action != "backup" or job.output_path is None or not job.output_path.is_file():
        raise HTTPException(status_code=404, detail="Completed backup file not found.")
    return BackupDownloadResponse(job.output_path, filename=job.filename, media_type="application/zip" if job.output_path.suffix.lower() == ".zip" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", background=BackgroundTask(_cleanup_job_staging, job_id))


@router.post("/client-backups/inspect")
def inspect(payload: dict = Body(...), _caller: CallerIdentity = Depends(require_scope("clients:manage"))) -> dict:
    try: return inspect_archive(_source(payload))
    except Exception as exc: _error(exc)


@router.post("/client-backups/restore")
def restore(payload: dict = Body(...), _caller: CallerIdentity = Depends(require_scope("clients:manage")), service: CredentialService = Depends(get_credential_service)) -> dict:
    try:
        return restore_archive(service, _source(payload), resolve_default_download_dir(resolve_app_root()), collision_policy=str(payload.get("collision_policy", "stop")), update_credentials=payload.get("update_credentials") is True)
    except Exception as exc: _error(exc)
    finally:
        if payload.get("staging_id"):
            backup_uploads.remove(str(payload["staging_id"]))
