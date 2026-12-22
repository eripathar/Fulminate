from __future__ import annotations

import asyncio
import shutil
from Application.storage_cleanup import remove_tree
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_typed_paths
from Application.sidecar.config import resolve_sidecar_address
from Application.sidecar.security import require_scope
from Application.sidecar.upload_limits import RETURN_IMPORT_BATCH_BYTES
from Application.utilities.file_hash_compare import (
    HashComparisonCancelled,
    calculate_file_hash,
    validate_file,
    validate_hash_algorithm,
    paths_refer_to_same_file,
    file_identity,
)

router = APIRouter(prefix="/api/utilities/compare-files", tags=["utilities"], dependencies=[Depends(require_scope("ui:ordinary"))])
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_READ_CHUNK_BYTES = 10 * 1024 * 1024


class ComparePathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file1_path: str = Field(min_length=1)
    file2_path: str = Field(min_length=1)
    compare_algorithm: str = "sha256"
    display_algorithm: str = "sha256"


@dataclass
class _CompareJob:
    job_id: str
    file1: Path
    file2: Path
    compare_algorithm: str
    display_algorithm: str
    cleanup_dir: Path | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    status: str = "queued"
    bytes_processed: int = 0
    total_bytes: int = 0
    result: dict[str, Any] | None = None
    error: str = ""
    task: asyncio.Task[None] | None = None
    identities: tuple[tuple[int, ...], tuple[int, ...]] = ((), ())
    owner: str = ""


_JOBS: dict[str, _CompareJob] = {}


def _ensure_local_authenticated_sidecar(request: Request) -> None:
    if not bool(getattr(request.app.state, "sidecar_token_configured", False)):
        raise HTTPException(status_code=503, detail="File comparison requires an authenticated local sidecar.")
    configured_host = str(resolve_sidecar_address().host or "").strip().lower()
    if configured_host not in _LOOPBACK_HOSTS:
        raise HTTPException(status_code=403, detail="File comparison is available only through the local sidecar.")


def _owned_job(job_id: str, user) -> _CompareJob:
    """L4: the person who started a comparison, or an Admin. Comparisons have no client."""
    job = _JOBS.get(job_id)
    is_admin = str(getattr(user, "role", "") or "").casefold() == "admin"
    if job is None or (job.owner != user.user_id and not is_admin):
        raise HTTPException(status_code=404, detail="The file comparison job was not found.")
    return job


def _algorithms(compare_algorithm: str, display_algorithm: str) -> tuple[str, str]:
    try:
        return validate_hash_algorithm(compare_algorithm), validate_hash_algorithm(display_algorithm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validated_paths(file1_path: str, file2_path: str) -> tuple[Path, Path]:
    try:
        return validate_file(Path(file1_path)), validate_file(Path(file2_path))
    except (ValueError, FileNotFoundError, PermissionError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _job_response(job: _CompareJob) -> dict[str, Any]:
    percent = round((job.bytes_processed / job.total_bytes) * 100) if job.total_bytes else 0
    return {
        "job_id": job.job_id,
        "status": job.status,
        "percent": min(100, percent),
        "bytes_processed": job.bytes_processed,
        "total_bytes": job.total_bytes,
        "result": job.result,
        "error": job.error,
    }


async def _create_job(
    file1: Path,
    file2: Path,
    compare_algorithm: str,
    display_algorithm: str,
    cleanup_dir: Path | None = None,
    owner: str = "",
) -> _CompareJob:
    job = _CompareJob(
        job_id=uuid.uuid4().hex,
        file1=file1,
        file2=file2,
        compare_algorithm=compare_algorithm,
        display_algorithm=display_algorithm,
        cleanup_dir=cleanup_dir,
        total_bytes=(file1.stat().st_size + file2.stat().st_size) * 4,
        identities=(file_identity(file1), file_identity(file2)),
        owner=owner,
    )
    _JOBS[job.job_id] = job
    job.task = asyncio.create_task(_run_job(job))
    return job


async def _run_job(job: _CompareJob) -> None:
    def progress(count: int) -> None:
        job.bytes_processed += count

    try:
        job.status = "running"
        hashes: dict[str, tuple[str, str]] = {}
        for algorithm in ("sha256", "sha512", "sha1", "md5"):
            hashes[algorithm] = (
                await asyncio.to_thread(
                    calculate_file_hash,
                    job.file1,
                    algorithm,
                    cancel_event=job.cancel_event,
                    on_progress=progress,
                    expected_identity=job.identities[0],
                ),
                await asyncio.to_thread(
                    calculate_file_hash,
                    job.file2,
                    algorithm,
                    cancel_event=job.cancel_event,
                    on_progress=progress,
                    expected_identity=job.identities[1],
                ),
            )
        if (file_identity(job.file1), file_identity(job.file2)) != job.identities:
            raise ValueError("Files changed during comparison. Compare again.")
        compare_file1_hash, compare_file2_hash = hashes[job.compare_algorithm]
        job.result = {
            "file1_hash": hashes[job.display_algorithm][0],
            "file2_hash": hashes[job.display_algorithm][1],
            "compare_file1_hash": compare_file1_hash,
            "compare_file2_hash": compare_file2_hash,
            "hashes": {
                algorithm: {"file1": values[0], "file2": values[1]}
                for algorithm, values in hashes.items()
            },
            "compare_algorithm": job.compare_algorithm,
            "display_algorithm": job.display_algorithm,
            "equal": compare_file1_hash == compare_file2_hash,
            "same_file": paths_refer_to_same_file(job.file1, job.file2),
        }
        job.bytes_processed = job.total_bytes
        job.status = "succeeded"
    except HashComparisonCancelled:
        job.status = "cancelled"
    except Exception as exc:
        job.error = str(exc) or "File comparison failed."
        job.status = "failed"
    finally:
        if job.cleanup_dir is not None:
            remove_tree(job.cleanup_dir, boundary=job.cleanup_dir.parent, ignore_errors=True)


@router.post("/jobs/path", status_code=202)
async def start_path_compare(payload: ComparePathRequest, request: Request, user=Depends(current_user)) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    await authorize_typed_paths(request, user, [payload.file1_path, payload.file2_path])
    compare_algorithm, display_algorithm = _algorithms(payload.compare_algorithm, payload.display_algorithm)
    file1, file2 = _validated_paths(payload.file1_path, payload.file2_path)
    return _job_response(await _create_job(file1, file2, compare_algorithm, display_algorithm, owner=user.user_id))


@router.post("/jobs/upload", status_code=202)
async def start_upload_compare(request: Request, user=Depends(current_user)) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    from Application.storage_paths import processing_temp, private_directory
    temp_dir = Path(tempfile.mkdtemp(prefix="compare-", dir=private_directory(processing_temp("compare-files"))))
    try:
        async with request.form(max_files=2, max_fields=4) as form:
            uploads = list(form.getlist("files"))
            if len(uploads) != 2 or not all(isinstance(item, UploadFile) for item in uploads):
                raise HTTPException(status_code=400, detail="Select exactly two files.")
            compare_algorithm, display_algorithm = _algorithms(
                str(form.get("compare_algorithm") or "sha256"),
                str(form.get("display_algorithm") or "sha256"),
            )
            staged: list[Path] = []
            total_bytes = 0
            for index, upload in enumerate(uploads):
                filename = Path(str(upload.filename or "")).name
                if not filename:
                    raise HTTPException(status_code=400, detail="Uploaded files must have names.")
                target = temp_dir / f"{index:02d}-{filename}"
                with target.open("xb") as handle:
                    while chunk := await upload.read(_READ_CHUNK_BYTES):
                        total_bytes += len(chunk)
                        if total_bytes > RETURN_IMPORT_BATCH_BYTES:
                            raise HTTPException(status_code=413, detail="The selected files exceed the 500 MB batch limit.")
                        handle.write(chunk)
                await upload.close()
                staged.append(target)
        job = await _create_job(staged[0], staged[1], compare_algorithm, display_algorithm, cleanup_dir=temp_dir,
                                owner=user.user_id)
        return _job_response(job)
    except MultiPartException as exc:
        remove_tree(temp_dir, boundary=temp_dir.parent, ignore_errors=True)
        raise HTTPException(status_code=400, detail="The upload payload could not be read.") from exc
    except BaseException:
        remove_tree(temp_dir, boundary=temp_dir.parent, ignore_errors=True)
        raise


@router.get("/jobs/{job_id}")
async def get_compare_job(job_id: str, request: Request, user=Depends(current_user)) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    job = _owned_job(job_id, user)
    return _job_response(job)


@router.delete("/jobs/{job_id}", status_code=202)
async def cancel_compare_job(job_id: str, request: Request, user=Depends(current_user)) -> dict[str, Any]:
    _ensure_local_authenticated_sidecar(request)
    job = _owned_job(job_id, user)
    if job.status in {"queued", "running"}:
        job.cancel_event.set()
        job.status = "cancelling"
    return _job_response(job)
