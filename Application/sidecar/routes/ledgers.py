from __future__ import annotations

import asyncio
import shutil
import tempfile
import uuid
from Application.processing.source_files.read_files import raw_file_run
from pathlib import Path
from typing import Any, Dict, Iterable

from fastapi import APIRouter, Depends, HTTPException, Request
from loguru import logger

from Application.downloads.availability_catalog import CELL_STATE_AVAILABLE
from Application.downloads.availability_store import StaleAvailabilityIndexError, availability_db_path, read_client_rows
from Application.path_layout import ledger_type_dir
from Application.processing.ingestion.periods import period_to_fy
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_folder, require_default_root, require_owned
from Application.sidecar.config import resolve_download_dir
from Application.sidecar.models import LedgerExportJobStatusResponse, LedgerExportStartRequest
from Application.sidecar.folder_open import open_path_in_front

router = APIRouter(prefix="/api/ledgers", tags=["ledgers"])

_JOBS: Dict[str, Dict[str, Any]] = {}
_LEDGER_EXPORTERS = {
    "ECL": ("ECL", "Application.ledgers.cashledger.ecl_consolidator", "export_ecl_excel"),
    "ECRL": ("ECrL", "Application.ledgers.creditledger.ecrl_consolidator", "export_ecrl_excel"),
    "ECRR": ("ECRR", "Application.ledgers.reversalreclaim.ecrr_consolidator", "export_ecrr_excel"),
}


def _build_fy_export_tag(fys: Iterable[str]) -> str:
    normalized = sorted({str(fy).strip() for fy in fys if str(fy).strip()})
    if not normalized:
        return "UNKNOWN"
    if len(normalized) == 1:
        return normalized[0]
    return f"{normalized[0]}_to_{normalized[-1]}"


def _load_exporter(ledger_kind: str):
    import importlib

    config = _LEDGER_EXPORTERS.get(str(ledger_kind or "").strip().upper())
    if config is None:
        raise HTTPException(status_code=400, detail=f"Unsupported ledger kind: {ledger_kind}")
    _, module_name, fn_name = config
    module = importlib.import_module(module_name)
    return config[0], getattr(module, fn_name)


def _selected_rows(download_root: Path, gstin_folder: str, ledger_kind: str, periods: list[str], progress_callback=None) -> list[tuple]:
    from Application.processing.source_files.select_files import select_files
    selected = select_files(download_root, gstin_folder, periods, ledger_kind, "csv", progress_callback=progress_callback)
    # Preserve the private row adapter consumed by this route and its callers.
    return [(str(path), None, None, None, period, ledger_kind, None, None, None,
             None, CELL_STATE_AVAILABLE, None, None, None, None, None)
            for period, paths in selected.files.items() for path in paths]


def _verify_selected_files(rows: list[tuple]) -> list[Path]:
    verified: list[Path] = []
    missing: list[str] = []
    for row in rows:
        candidate = Path(str(row[0] or "")).expanduser()
        if candidate.exists() and candidate.is_file():
            verified.append(candidate)
        else:
            missing.append(str(candidate))
    if missing:
        raise FileNotFoundError(
            "Selected ledger files are missing on disk. Refresh the downloads matrix and try again."
        )
    return verified


@router.post("/export", response_model=LedgerExportJobStatusResponse)
async def start_ledger_export(req: LedgerExportStartRequest, request: Request,
                              user=Depends(current_user)) -> LedgerExportJobStatusResponse:
    try:
        root = resolve_download_dir(req.base_dir, reject_relative=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    require_default_root(request, req.base_dir)
    client_id = await authorize_folder(user, str(req.gstin_folder or "").strip(), root)
    result = await start_ledger_operation(req)
    _JOBS[result.job_id].update(owner=user.user_id, client_id=client_id)
    return result


async def start_ledger_operation(req: LedgerExportStartRequest, *, native_open: bool = True, on_output=None,
                                 track_task=None, remote_context=None) -> LedgerExportJobStatusResponse:
    gstin_folder = str(req.gstin_folder or "").strip()
    if not gstin_folder:
        raise HTTPException(status_code=400, detail="A GSTIN folder is required for ledger export.")
    try:
        download_root = resolve_download_dir(req.base_dir, reject_relative=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if str(req.base_dir or "").strip():
        logger.info(f"Ledger export using request download root override: {download_root}")
    periods = [str(period or "").strip() for period in req.periods if str(period or "").strip()]
    if not periods:
        raise HTTPException(status_code=400, detail="Select at least one month for ledger export.")

    ledger_kind_key = str(req.ledger_kind or "").strip().upper()
    ledger_folder_name, exporter = _load_exporter(ledger_kind_key)
    job_id = str(uuid.uuid4())

    @raw_file_run
    async def _run() -> None:
        try:
            try:
                rows = _selected_rows(download_root, gstin_folder, ledger_kind_key, periods, progress_callback=lambda message: _JOBS[job_id]["warnings"].append(message))
            except StaleAvailabilityIndexError as exc:
                raise ValueError("The ledger file index is out of date. Select this client in Downloads and use Rescan files.") from exc
            if not rows:
                raise FileNotFoundError("No available monthly ledger files found in the current availability index.")
            files = _verify_selected_files(rows)
            fy_tag = _build_fy_export_tag(period_to_fy(period) for period in periods)
            output_dir = ledger_type_dir(download_root, gstin_folder, ledger_folder_name)
            output_dir.mkdir(parents=True, exist_ok=True)

            with tempfile.TemporaryDirectory(prefix=f"ledger-export-{ledger_kind_key.lower()}-") as temp_dir:
                temp_root = Path(temp_dir)
                for source in files:
                    destination = temp_root / source.name
                    from Application.processing.source_files.read_files import read_source_bytes
                    destination.write_bytes(read_source_bytes(source))
                kwargs = {
                    "output_dir": output_dir,
                    "fy_tag_override": fy_tag,
                    "hide_full_zero_columns": bool(req.hide_full_zero_columns),
                    "colorful": bool(req.colorful),
                }
                if ledger_kind_key in {"ECL", "ECRL"}:
                    kwargs["hide_total_columns"] = bool(req.hide_total_columns)
                output_path = await asyncio.to_thread(
                    exporter,
                    temp_root,
                    gstin_folder,
                    **kwargs,
                )
            if output_path is None:
                raise RuntimeError("Ledger export produced no output file.")

            if on_output is not None:
                await asyncio.to_thread(on_output, job_id, Path(output_path))
            from Application.sidecar.completed_output_identity import capture_outputs
            _JOBS[job_id]["completed_output_identity"] = await asyncio.to_thread(capture_outputs, [output_path])
            _JOBS[job_id]["status"] = "done"
            _JOBS[job_id]["message"] = "Export complete"
            _JOBS[job_id]["output_path"] = str(output_path)
            _JOBS[job_id]["output_name"] = Path(output_path).name
            try:
                if native_open:
                    open_path_in_front(Path(output_path).parent)
            except Exception:
                pass
        except Exception as exc:
            _JOBS[job_id]["status"] = "error"
            _JOBS[job_id]["message"] = str(exc)
            _JOBS[job_id]["errors"].append(str(exc))

    _JOBS[job_id] = {
        "status": "running",
        "gstin_folder": gstin_folder,
        "download_root": str(download_root),
        "portal_type": "GST",
        "message": "Preparing export",
        "output_path": None,
        "output_name": None,
        "errors": [],
        "warnings": [],
    }
    if remote_context is not None:
        _JOBS[job_id].update(remote_job=True, owner=remote_context.principal_id.removeprefix("user:"),
                             client_id=remote_context.client_id)
    task = asyncio.create_task(_run())
    if track_task is not None:
        track_task(task)
    return LedgerExportJobStatusResponse(job_id=job_id, status="running", message="Preparing export")


@router.get("/export/{job_id}", response_model=LedgerExportJobStatusResponse)
async def ledger_export_status(job_id: str, user=Depends(current_user)) -> LedgerExportJobStatusResponse:
    job = _JOBS.get(job_id)
    require_owned(user, job, not_found="Ledger export job not found")
    return LedgerExportJobStatusResponse(
        job_id=job_id,
        status=str(job.get("status", "running")),
        message=str(job.get("message", "")),
        output_path=job.get("output_path"),
        output_name=job.get("output_name"),
        errors=list(job.get("errors", [])),
        warnings=list(job.get("warnings", [])),
    )
