from __future__ import annotations

import asyncio
import json
import shutil
from Application.storage_cleanup import remove_tree
from pathlib import Path
from typing import Dict, List

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from Application.sidecar.config import resolve_default_download_dir, resolve_download_dir
from Application.sidecar.upload_limits import RETURN_IMPORT_BATCH_BYTES as MAX_BATCH_BYTES
from Application.path_layout import raw_return_type_dir
from Application.processing.ingestion.periods import period_to_fy
from Application.sidecar.return_import_runtime import (
    bind_staging_client,
    staging_owner,
    staging_client,
    cache_result,
    cached_result,
    cleanup_staging,
    create_staging_dir,
    request_cache_key,
)
from Application.sidecar.security import require_scope
from Application.security.authentication.routes import current_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.client_access import _is_admin, authorize_folder, authorize_input_paths, require_default_root, validate_folder_path
router = APIRouter(prefix="/api/return-import", tags=["return-import"], dependencies=[Depends(require_scope("ui:ordinary"))])
MAX_BATCH_FILES = 100


class ReturnImportReviewRequest(BaseModel):
    base_dir: str = ""
    gstin_folder: str = Field(min_length=1)
    source_dir: str = Field(min_length=1)
    missing: Dict[str, List[str]] = Field(default_factory=dict)
    return_type: str = ""


class ReturnImportPathsRequest(BaseModel):
    base_dir: str = ""
    gstin_folder: str = Field(min_length=1)
    paths: List[str] = Field(default_factory=list)
    missing: Dict[str, List[str]] = Field(default_factory=dict)
    return_type: str = Field(min_length=1)


class ReturnCoverageRequest(BaseModel):
    base_dir: str = ""
    gstin_folder: str = Field(min_length=1)
    periods: List[str] = Field(default_factory=list)
    return_type: str = Field(min_length=1)
    allow_gstr1_json: bool = True
    require_sysgen_pdf: bool = False


class ReturnImportExecuteRequest(ReturnImportReviewRequest):
    selected_item_ids: List[str] = Field(default_factory=list)
    conflict_action: str = "skip"
    save: bool = True


class ReturnImportCleanupRequest(BaseModel):
    source_dir: str


def _next_upload_path(directory: Path, filename: str) -> Path:
    safe_name = Path(str(filename or "upload.bin")).name
    candidate = directory / safe_name
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        numbered = directory / f"{candidate.stem}_{index:03d}{candidate.suffix}"
        if not numbered.exists():
            return numbered
    raise ValueError(f"Could not allocate upload filename for {safe_name}")


def _download_root(raw_path: str) -> Path:
    return resolve_download_dir(raw_path, reject_relative=True) if str(raw_path or "").strip() else resolve_default_download_dir()


def _request_cache_key(req: "ReturnImportExecuteRequest") -> str:
    return request_cache_key(req.model_dump(), _download_root(req.base_dir))


def _source_label(return_type: str) -> str:
    normalized = str(return_type or "").strip().upper()
    labels = {"GSTR1": "GSTR1 ZIP", "GSTR1_PDF": "GSTR1 PDF", "GSTR2B": "GSTR2B JSON", "GSTR3B": "GSTR3B PDF"}
    if normalized not in labels: raise ValueError("Unsupported reconciliation return source")
    return labels[normalized]


async def _stage_upload(upload: UploadFile, target: Path, used_bytes: int) -> int:
    total = used_bytes
    with target.open("wb") as handle:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BATCH_BYTES:
                raise ValueError("The selected files exceed the 500 MB batch limit")
            handle.write(chunk)
    return total


def _copy_native_paths(paths: List[str], staging_dir: Path) -> None:
    if not paths or len(paths) > MAX_BATCH_FILES:
        raise ValueError("Select between 1 and 100 files")
    total = 0
    for raw_path in paths:
        source = Path(raw_path).expanduser().resolve()
        if not source.is_file():
            raise ValueError(f"Selected file was not found: {source.name}")
        total += source.stat().st_size
        if total > MAX_BATCH_BYTES:
            raise ValueError("The selected files exceed the 500 MB batch limit")
        shutil.copy2(source, _next_upload_path(staging_dir, source.name))


def _coverage(base_dir: Path, gstin_folder: str, periods: List[str], return_type: str, allow_gstr1_json: bool = True, require_sysgen_pdf: bool = False) -> dict:
    normalized = str(return_type or "").strip().upper()
    requested = [str(period).strip() for period in periods if str(period).strip()]
    from Application.downloads.index.file_locations import availability_db_path
    from Application.downloads.index.find_files import get_client_index_state
    index_state = get_client_index_state(availability_db_path(base_dir, gstin_folder), base_dir, gstin_folder)
    available: set[str] = set()
    selections: list[tuple[str, str, bool, bool]]
    if normalized == "GSTR2B":
        selections = [("GSTR2B", "json", False, True)]
    elif normalized == "GSTR3B" and require_sysgen_pdf:
        selections = [("GSTR3B", "pdf", True, True)]
    elif normalized in {"GSTR1_PDF", "GSTR3B"}:
        scan_type = "GSTR1" if normalized == "GSTR1_PDF" else "GSTR3B"
        selections = [(scan_type, "pdf", False, True)]
        if normalized == "GSTR3B": selections.append((scan_type, "json", False, True))
    elif normalized == "GSTR1":
        selections = [("GSTR1", "json" if allow_gstr1_json else "zip", False, True)]
    else:
        raise ValueError("Unsupported reconciliation return source")
    from Application.processing.source_files.select_files import find_indexed_coverage, select_files
    for kind, file_format, sysgen_only, complete_only in selections:
        available.update(find_indexed_coverage(base_dir, gstin_folder, requested, kind, file_format,
                                                sysgen_only=sysgen_only, complete_only=complete_only))
    missing = [period for period in requested if period not in available]
    if missing:
        for kind, file_format, sysgen_only, complete_only in selections:
            available.update(select_files(base_dir, gstin_folder, missing, kind, file_format,
                                          sysgen_only=sysgen_only, complete_only=complete_only).files)
    found = [period for period in requested if period in available]
    missing = [period for period in requested if period not in available]
    return {"available_periods": found, "missing_periods": missing, "available": len(found), "total": len(requested), "index_state": index_state}


@router.post("/coverage")
async def return_coverage(req: ReturnCoverageRequest, request: Request, user=Depends(current_user)) -> dict:
    await _authorize(request, user, req.base_dir, req.gstin_folder)
    try:
        return await asyncio.to_thread(
            _coverage, _download_root(req.base_dir), req.gstin_folder, req.periods, req.return_type, req.allow_gstr1_json, req.require_sysgen_pdf
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


_MATRIX_KEYS = {
    "GSTR1 ZIP": "GSTR1_zip",
    "GSTR1 PDF": "GSTR1_pdf",
    "GSTR2B JSON": "GSTR2B_json",
    "GSTR3B JSON": "GSTR3B_json",
    "GSTR3B PDF": "GSTR3B_pdf",
    "GSTR3B SysGen PDF": "GSTR3B_sysgen_pdf",
    "ECL CSV": "ECL",
    "ECrL CSV": "ECRL",
    "ECRR CSV": "ECRR",
}


def _remaining_missing(matrix: dict, missing: Dict[str, List[str]]) -> Dict[str, List[str]]:
    available: set[tuple[str, str]] = set()
    for financial_year in matrix.get("financial_years") or []:
        for row in financial_year.get("rows") or []:
            period = str(row.get("period") or "")
            cells = row.get("cells") or {}
            for label, key in _MATRIX_KEYS.items():
                if str((cells.get(key) or {}).get("state") or "") == "available":
                    available.add((label, period))
    return {
        label: [period for period in periods if (label, str(period)) not in available]
        for label, periods in missing.items()
        if any((label, str(period)) not in available for period in periods)
    }


@router.post("/review")
async def review_import(req: ReturnImportReviewRequest, request: Request, user=Depends(current_user)) -> dict:
    client_id = await _authorize(request, user, req.base_dir, req.gstin_folder)
    await _require_staging_owner(request, user, req.source_dir, client_id, _download_root(req.base_dir))
    from Application.business_workflows.manual_return_review import review_return_import

    try:
        review = await asyncio.to_thread(
            review_return_import,
            base_dir=_download_root(req.base_dir),
            gstin_folder=req.gstin_folder,
            source_dir=Path(req.source_dir),
            missing=req.missing,
            return_type=req.return_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not review selected folder: {exc}") from exc
    return review.to_dict()


@router.post("/review-upload")
async def review_uploaded_files(
    base_dir: str = Form(""),
    gstin_folder: str = Form(...),
    missing_json: str = Form("{}"),
    files: List[UploadFile] = File(...),
    return_type: str = Form(""),
    user=Depends(current_user),
    request: Request = None,
) -> dict:
    from Application.business_workflows.manual_return_review import review_return_import

    client_id = await _authorize(request, user, base_dir, gstin_folder)
    staging_dir = create_staging_dir()
    bind_staging_client(staging_dir, client_id, user.user_id)
    try:
        missing = json.loads(missing_json)
        if not isinstance(missing, dict):
            raise ValueError("Missing-return details are invalid")
        if not files or len(files) > MAX_BATCH_FILES:
            raise ValueError("Select between 1 and 100 files")
        used_bytes = 0
        for upload in files:
            target = _next_upload_path(staging_dir, str(upload.filename or "upload.bin"))
            used_bytes = await _stage_upload(upload, target, used_bytes)
        review = await asyncio.to_thread(
            review_return_import,
            base_dir=_download_root(base_dir),
            gstin_folder=gstin_folder,
            source_dir=staging_dir,
            missing=missing,
            return_type=return_type,
        )
    except ValueError as exc:
        remove_tree(staging_dir, boundary=staging_dir.parent, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        remove_tree(staging_dir, boundary=staging_dir.parent, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Could not review uploaded files: {exc}") from exc
    return review.to_dict()


@router.post("/review-paths")
async def review_native_paths(req: ReturnImportPathsRequest, request: Request, user=Depends(current_user)) -> dict:
    from Application.business_workflows.manual_return_review import review_return_import

    client_id = await _authorize(request, user, req.base_dir, req.gstin_folder)
    await authorize_input_paths(request, user, req.paths, _download_root(req.base_dir))
    staging_dir = create_staging_dir()
    bind_staging_client(staging_dir, client_id, user.user_id)
    try:
        await asyncio.to_thread(_copy_native_paths, req.paths, staging_dir)
        review = await asyncio.to_thread(
            review_return_import,
            base_dir=_download_root(req.base_dir),
            gstin_folder=req.gstin_folder,
            source_dir=staging_dir,
            missing=req.missing,
            return_type=req.return_type,
        )
    except ValueError as exc:
        remove_tree(staging_dir, boundary=staging_dir.parent, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        remove_tree(staging_dir, boundary=staging_dir.parent, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Could not review selected files: {exc}") from exc
    return review.to_dict()


@router.post("/execute")
async def execute_import(req: ReturnImportExecuteRequest, request: Request, user=Depends(current_user)) -> dict:
    from Application.business_workflows.manual_return_import_v2 import execute_reviewed_return_import
    from Application.business_workflows.manual_return_review import review_return_import
    from Application.sidecar.activity_adapters import publish_return_import_activity

    client_id = await _authorize(request, user, req.base_dir, req.gstin_folder)
    await _require_staging_owner(request, user, req.source_dir, client_id, _download_root(req.base_dir))
    cache_key = _request_cache_key(req)
    cached = cached_result(cache_key)
    if cached is not None:
        return cached
    download_root = _download_root(req.base_dir)
    try:
        if not req.save:
            review = await asyncio.to_thread(
                review_return_import,
                base_dir=download_root,
                gstin_folder=req.gstin_folder,
                source_dir=Path(req.source_dir),
                missing=req.missing,
                return_type=req.return_type,
            )
            by_id = {item.item_id: item for item in review.items}
            missing_ids = set(req.selected_item_ids) - set(by_id)
            if missing_ids:
                raise ValueError("Selected files changed after review; select them again")
            selected = [by_id[item_id] for item_id in req.selected_item_ids if by_id[item_id].selectable]
            periods = [item.period for item in selected]
            if len(periods) != len(set(periods)):
                raise ValueError("Choose only one incoming source for each return period")
            temporary_paths = [path for item in selected for path in item.source_paths]
            selected_names = [name for item in selected for name in item.source_names]
            label = _source_label(req.return_type)
            remaining = {
                key: [period for period in values if period not in set(periods)]
                for key, values in req.missing.items()
                if key != label or any(period not in set(periods) for period in values)
            }
            publish_return_import_activity(
                gstin_folder=req.gstin_folder,
                return_type=req.return_type,
                selected_names=selected_names,
                imported=len(temporary_paths),
                skipped=len(review.items) - len(selected),
                saved=False,
                skipped_details=[
                    f"{', '.join(item.source_names)} — {item.reason or item.status}"
                    for item in review.items if item not in selected
                ],
            )
            response = {
                "imported_files": len(temporary_paths),
                "skipped_files": len(review.items) - len(selected),
                "imported_by_label": {label: len(selected)},
                "messages": ["Using imported return files temporarily for this reconciliation."],
                "remaining_missing": remaining,
                "temporary_paths": temporary_paths,
                "selected_names": selected_names,
                "saved": False,
            }
            cache_result(cache_key, response)
            return response
        saved_review = await asyncio.to_thread(
            review_return_import,
            base_dir=download_root,
            gstin_folder=req.gstin_folder,
            source_dir=Path(req.source_dir),
            missing=req.missing,
            return_type=req.return_type,
        )
        selected_names = [
            name for item in saved_review.items if item.item_id in set(req.selected_item_ids)
            for name in item.source_names
        ]
        result = await asyncio.to_thread(
            execute_reviewed_return_import,
            base_dir=download_root,
            gstin_folder=req.gstin_folder,
            source_dir=Path(req.source_dir),
            missing=req.missing,
            selected_item_ids=set(req.selected_item_ids),
            conflict_action=req.conflict_action,
            return_type=req.return_type,
            reviewed=saved_review,
        )
        from Application.sidecar.return_import_index import index_imported_files
        matrix, index_error = await index_imported_files(download_root, req.gstin_folder, result)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not import selected returns: {exc}") from exc
    remaining = _remaining_missing(matrix, req.missing)
    if index_error:
        from Application.processing.source_files.select_files import select_files
        remaining = {}
        for label, periods in req.missing.items():
            column = _MATRIX_KEYS.get(label, "")
            kind, _, file_format = column.partition("_")
            selected = await asyncio.to_thread(select_files, download_root, req.gstin_folder,
                periods, kind, "pdf" if file_format == "sysgen_pdf" else file_format or "csv",
                sysgen_only=file_format == "sysgen_pdf", register=False)
            absent = [period for period in periods if period not in selected.files]
            if absent:
                remaining[label] = absent
    total_skipped = result.skipped_files + sum(
        item.item_id not in set(req.selected_item_ids) for item in saved_review.items
    )
    publish_return_import_activity(
        gstin_folder=req.gstin_folder,
        return_type=req.return_type or "GST return",
        selected_names=selected_names,
        imported=result.imported_files,
        skipped=total_skipped,
        saved=True,
        skipped_details=[
            f"{', '.join(item.source_names)} — {item.reason or item.status}"
            for item in saved_review.items
            if item.item_id not in set(req.selected_item_ids)
            or (req.conflict_action == "skip" and item.conflict_kind in {"different_existing", "corrupt_existing"})
        ],
    )
    if not remaining and not result.import_error:
        cleanup_staging(req.source_dir)
    from Application.processing.source_files.read_files import INDEX_WARNING
    response = {
        **result.to_dict(),
        "skipped_files": total_skipped,
        "remaining_missing": remaining,
        "temporary_paths": [],
        "selected_names": selected_names,
        "saved": True,
        "index_error": index_error,
        "warnings": [INDEX_WARNING] if index_error else [],
    }
    cache_result(cache_key, response, source_removed=not remaining and not result.import_error)
    return response


@router.post("/cleanup")
async def cleanup_import(req: ReturnImportCleanupRequest, user=Depends(current_user)) -> dict:
    owner = staging_client(req.source_dir)
    if owner is None:
        raise HTTPException(403, "This import staging folder is unavailable.")
    require_client_access(user, owner)
    if staging_owner(req.source_dir) != user.user_id and not _is_admin(user):
        raise HTTPException(403, "This import staging folder is unavailable.")
    return {"cleaned": cleanup_staging(req.source_dir)}


async def _authorize(request: Request, user, base_dir: str, gstin_folder: str) -> str:
    require_default_root(request, base_dir)
    client_id = await authorize_folder(user, gstin_folder)
    validate_folder_path(_download_root(base_dir), gstin_folder)
    return client_id


async def _require_staging_owner(request: Request, user, source_dir: str, client_id: str, root: Path) -> None:
    """A server-issued staging folder must belong to this client and starter (or an Admin);
    any other folder is a typed server path."""
    owner = staging_client(source_dir)
    if owner is None:
        await authorize_input_paths(request, user, [source_dir], root)
        return
    if owner != client_id or (staging_owner(source_dir) != user.user_id and not _is_admin(user)):
        raise HTTPException(403, "This import staging folder is unavailable.")
