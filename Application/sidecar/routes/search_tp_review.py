from __future__ import annotations

import asyncio
import csv
import io
import re
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from Application.processing.source_files.file_access import SourceFileInUseError, report_source_lock
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_typed_paths
from Application.processing.source_files.xlsx_workbook import INVALID_XLSX_MESSAGE, XLSX_INPUT_SUFFIXES, open_xlsx_stream
from Application.business_rules.gstin_recovery import recover_gstin_candidates
from Application.business_rules.gstin_rules import review_gstin_inputs
from Application.sidecar.search_tp_sidecar import (
    SearchTpCorrectionSuggestionResponse,
    SearchTpInvalidGstinResponse,
    SearchTpLocalRecoveryRequest,
    SearchTpLocalRecoveryResponse,
    SearchTpPanMatchResponse,
    SearchTpPanRecoveryRequest,
    SearchTpPanRecoveryResponse,
    SearchTpPathReviewRequest,
    SearchTpRecoveryCandidateResponse,
    SearchTpReviewResponse,
)
from .search_tp_runtime import resolve_search_tp_browser_choice

router = APIRouter()
_TOKEN_RE = re.compile(r"[\s,;|]+")
SEARCH_TP_MAX_FILE_BYTES = 15 * 1024 * 1024
SEARCH_TP_MAX_EXPANDED_BYTES = 100 * 1024 * 1024
SEARCH_TP_MAX_ZIP_ENTRIES = 10000
_SUPPORTED_UPLOAD_SUFFIXES = {".csv", ".xls", ".xlsx"}


def _split_manual_text(value: str) -> list[str]:
    return [part.strip() for part in _TOKEN_RE.split(str(value or "")) if part.strip()]


def _read_column_a(content: bytes, filename: str) -> list[str]:
    if len(content) > SEARCH_TP_MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="The selected file exceeds the 15 MB limit.")
    suffix = Path(filename).suffix.lower()
    if suffix in XLSX_INPUT_SUFFIXES:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                if len(entries) > SEARCH_TP_MAX_ZIP_ENTRIES or sum(item.file_size for item in entries) > SEARCH_TP_MAX_EXPANDED_BYTES:
                    raise HTTPException(status_code=413, detail="The expanded workbook exceeds the supported size limit.")
        except zipfile.BadZipFile as exc:
            raise HTTPException(status_code=400, detail=INVALID_XLSX_MESSAGE) from exc
    if suffix == ".csv":
        text = content.decode("utf-8-sig", errors="replace")
        return [row[0] for row in csv.reader(io.StringIO(text)) if row]
    if suffix in XLSX_INPUT_SUFFIXES:
        try:
            with open_xlsx_stream(io.BytesIO(content)) as workbook:
                sheet = workbook.worksheets[0]
                sheet.reset_dimensions()
                return [str(value) if value is not None else ""
                        for (value,) in sheet.iter_rows(min_col=1, max_col=1, values_only=True)]
        except Exception as exc:
            raise HTTPException(status_code=400, detail=INVALID_XLSX_MESSAGE) from exc
    raise HTTPException(status_code=400, detail="Upload an .xlsx, .xls, or .csv file.")


async def _read_upload_column_a(file: UploadFile | None) -> list[str]:
    if file is None:
        return []
    filename = Path(str(file.filename or "")).name
    content = await file.read(SEARCH_TP_MAX_FILE_BYTES + 1)
    return _read_column_a(content, filename)


def _read_selected_path_column_a(file_path: str) -> list[str]:
    try:
        path = Path(file_path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail="The selected file is no longer available.") from exc
    if not path.is_file() or path.suffix.lower() not in _SUPPORTED_UPLOAD_SUFFIXES:
        raise HTTPException(status_code=400, detail="Select an .xlsx, .xls, or .csv file.")
    try:
        with report_source_lock(path), path.open("rb") as stream:
            return _read_column_a(stream.read(SEARCH_TP_MAX_FILE_BYTES + 1), path.name)
    except SourceFileInUseError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Could not read the selected file: {path.name}") from exc


def _review_response(values: list[object]) -> SearchTpReviewResponse:
    review = review_gstin_inputs(values)
    return SearchTpReviewResponse(
        valid=review.valid,
        invalid=[SearchTpInvalidGstinResponse(raw=item.raw, gstin=item.gstin, message=item.message) for item in review.invalid],
        suggestions=[
            SearchTpCorrectionSuggestionResponse(
                raw=item.raw,
                original=item.original,
                corrected=item.corrected,
                changes=list(item.changes),
            )
            for item in review.suggestions
        ],
        duplicates=review.duplicates,
        ignored_headers=review.ignored_headers,
    )


@router.post("/review", response_model=SearchTpReviewResponse)
async def review_search_tp_input(
    manual_text: str = Form(default=""),
    file: UploadFile | None = File(default=None),
) -> SearchTpReviewResponse:
    values: list[object] = _split_manual_text(manual_text)
    values.extend(await _read_upload_column_a(file))
    return _review_response(values)


@router.post("/review-path", response_model=SearchTpReviewResponse)
async def review_search_tp_path(req: SearchTpPathReviewRequest, request: Request,
                                user=Depends(current_user)) -> SearchTpReviewResponse:
    await authorize_typed_paths(request, user, [req.file_path])
    values: list[object] = _split_manual_text(req.manual_text)
    values.extend(_read_selected_path_column_a(req.file_path))
    return _review_response(values)


@router.post("/recovery/local", response_model=SearchTpLocalRecoveryResponse)
async def recover_search_tp_input(req: SearchTpLocalRecoveryRequest) -> SearchTpLocalRecoveryResponse:
    try:
        result = recover_gstin_candidates(
            req.original,
            positions=req.positions,
            wildcard_count=req.wildcard_count,
            max_candidates=min(20, max(1, req.max_candidates)),
            unrestricted=req.unrestricted,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SearchTpLocalRecoveryResponse(
        original=result.original,
        pattern=result.pattern,
        selected_positions=list(result.selected_positions),
        suggested_positions=list(result.suggested_positions),
        candidates=[
            SearchTpRecoveryCandidateResponse(
                gstin=item.gstin,
                changes=list(item.changes),
                score=item.score,
                reason=item.reason,
            )
            for item in result.candidates
        ],
        pan=result.pan,
        pan_valid=result.pan_valid,
        truncated=result.truncated,
    )


@router.post("/recovery/pan", response_model=SearchTpPanRecoveryResponse)
async def recover_search_tp_by_pan(req: SearchTpPanRecoveryRequest) -> SearchTpPanRecoveryResponse:
    from Application.utilities.search_tp.recovery_service import search_registrations_by_pan

    try:
        matches = await asyncio.to_thread(
            search_registrations_by_pan,
            req.pan,
            headless=req.headless,
            browser_choice=resolve_search_tp_browser_choice(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return SearchTpPanRecoveryResponse(
        pan=req.pan.strip().upper(),
        matches=[SearchTpPanMatchResponse(**item.__dict__) for item in matches],
    )
