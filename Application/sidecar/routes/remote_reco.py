"""Private reconciliation HTTP contracts; no local path handlers are invoked."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from Application.processing.source_files.xlsx_workbook import InvalidXlsxError, XLSX_INPUT_SUFFIXES, xlsx_sheet_names
from Application.processing.reco.common.review_snapshot import ReviewSessionExpiredError, ReviewSessionMismatchError
from Application.sidecar.remote_processing_inputs import ANNUAL_8A_EXTENSIONS, BOOK_EXTENSIONS, ProcessingWorkflow, resolve_input
from Application.sidecar.remote_reco_operations import (
    job_response, review_page, save_business_settings, setup, start_job, tally_import, template,
)
from Application.sidecar.remote_reco_requests import RemoteRecoRequest
from Application.sidecar.remote_services import remote_services
from Application.sidecar.tally_import_store import TallyImportExpiredError

router = APIRouter()


class CustomerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str


class SettingsRequest(CustomerRequest):
    reco_kind: str
    effective_settings: dict = Field(default_factory=dict)
    advanced_open: bool = False


class TemplateRequest(CustomerRequest):
    reco_kind: str = "purchase_vs_2b"
    template_name: str = ""


class InspectRequest(CustomerRequest):
    input_id: str
    header_row: int | None = None
    column_mapping: dict[str, int] | None = None
    sheet_name: str | None = None


class SavedInputRequest(CustomerRequest):
    input_id: str
    workflow: ProcessingWorkflow


@router.post("/reco/input/select-existing")
async def saved_input(payload: SavedInputRequest, request: Request) -> dict:
    services, context, _, _, _ = dependencies(request, payload.client_id)
    try:
        extensions = ANNUAL_8A_EXTENSIONS if payload.workflow == "gstr8a_vs_2b" else BOOK_EXTENSIONS
        path = await services.run_file_operation(resolve_input, services, context,
            payload.input_id, payload.workflow, extensions=extensions)
        sheets = await services.run_file_operation(xlsx_sheet_names, path) if path.suffix.lower() in XLSX_INPUT_SUFFIXES else []
        return {"input_id": payload.input_id, "file_name": path.name, "sheet_names": sheets}
    except InvalidXlsxError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ValueError, OSError):
        raise HTTPException(404, "The selected workbook input is unavailable.") from None


class TallyRequest(CustomerRequest):
    b2b_input_id: str
    b2b_sheet: str
    cdn_input_id: str | None = None
    cdn_sheet: str | None = None
    ignore_reverse_charge: bool = True


def dependencies(request: Request, client_id: str):
    from Application.sidecar.routes.remote import app_root, selected_customer
    root, folder = selected_customer(request, client_id)
    services = remote_services(request)
    return services, services.context(request, client_id), root, folder, app_root(request)


@router.get("/reco/setup")
async def get_setup(request: Request, client_id: str, reco_kind: str) -> dict:
    _, _, root, folder, app_root = dependencies(request, client_id)
    try:
        return await asyncio.to_thread(setup, root, folder, app_root, reco_kind)
    except (ValueError, OSError):
        raise HTTPException(422, "Reconciliation setup could not be loaded.") from None


# TODO: any signed-in user may save these shared Reco settings for now.
# Later: split into firm-scoped settings (Admin-only save) and per-person profile settings,
# and let staff run with unsaved settings.
@router.post("/reco/save-settings")
async def settings(payload: SettingsRequest, request: Request) -> dict:
    _, _, _, _, app_root = dependencies(request, payload.client_id)
    try:
        return await asyncio.to_thread(save_business_settings, app_root, payload.reco_kind,
                                       payload.effective_settings, payload.advanced_open)
    except (ValueError, OSError):
        raise HTTPException(422, "Reconciliation settings could not be saved.") from None


@router.post("/reco/template")
async def create_template(payload: TemplateRequest, request: Request) -> dict:
    services, context, root, folder, _ = dependencies(request, payload.client_id)
    try:
        return await services.run_file_operation(template, services, context, root, folder,
                                       payload.reco_kind, payload.template_name)
    except (ValueError, OSError):
        raise HTTPException(422, "The reconciliation template could not be created.") from None


@router.post("/reco/purchase-import/inspect")
async def inspect(payload: InspectRequest, request: Request) -> dict:
    from Application.processing.reco.purchase_2b.register_mapping import inspect_purchase_source
    services, context, _, _, _ = dependencies(request, payload.client_id)
    def operation():
        path = resolve_input(services, context, payload.input_id, "purchase_vs_2b", extensions=BOOK_EXTENSIONS)
        return inspect_purchase_source(path, header_row=payload.header_row,
                                       column_mapping=payload.column_mapping, sheet_name=payload.sheet_name)
    try:
        return await services.run_file_operation(operation)
    except (ValueError, OSError):
        raise HTTPException(422, "The purchase workbook could not be inspected.") from None


@router.post("/reco/tally-import")
async def import_tally(payload: TallyRequest, request: Request) -> dict:
    services, context, _, folder, _ = dependencies(request, payload.client_id)
    def operation():
        b2b = resolve_input(services, context, payload.b2b_input_id, "purchase_vs_2b", extensions=BOOK_EXTENSIONS)
        cdn = resolve_input(services, context, payload.cdn_input_id, "purchase_vs_2b", extensions=BOOK_EXTENSIONS) if payload.cdn_input_id else None
        return tally_import(services, context, folder, b2b,
                                       payload.b2b_sheet, cdn, payload.cdn_sheet, payload.ignore_reverse_charge)
    try:
        return await services.run_file_operation(operation)
    except (ValueError, OSError):
        raise HTTPException(422, "The Tally workbook could not be imported.") from None


async def _start(payload: RemoteRecoRequest, request: Request, mode: str) -> dict:
    services, context, root, folder, app_root = dependencies(request, payload.client_id)
    registry = request.app.state.module_registry
    modules = {name: registry.has_module(name) for name in ("download-pw", "download-api")}
    try:
        async with services.annual_input_lock:
            return await services.invoke_once(context, request, payload.model_dump(), lambda: start_job(services, context, root, folder, app_root, payload, mode, modules))
    except ReviewSessionExpiredError:
        raise HTTPException(410, "This reconciliation review expired. Prepare it again.") from None
    except TallyImportExpiredError:
        raise HTTPException(410, "This Tally import expired. Import the workbook again.") from None
    except ReviewSessionMismatchError:
        raise HTTPException(409, "The reconciliation inputs changed. Prepare the review again.") from None
    except (ValueError, KeyError, OSError):
        raise HTTPException(422, "The reconciliation inputs are unavailable. Review the selected files and periods.") from None
    except RuntimeError as exc:
        if str(exc) == "A reconciliation is already running.":
            raise HTTPException(409, "A reconciliation is already running for this saved client.") from None
        raise HTTPException(500, "Could not start reconciliation worker.") from None


@router.post("/reco/prepare-job")
async def prepare(payload: RemoteRecoRequest, request: Request) -> dict:
    return await _start(payload, request, "prepare")


@router.post("/reco/run-job")
async def run(payload: RemoteRecoRequest, request: Request) -> dict:
    return await _start(payload, request, "run")


@router.get("/reco/job/{job_id}")
async def status(job_id: str, request: Request, client_id: str) -> dict:
    services, context, root, _, _ = dependencies(request, client_id)
    try:
        return await job_response(services, context, root, job_id)
    except (KeyError, ValueError, OSError):
        raise HTTPException(404, "The selected reconciliation job or output is unavailable.") from None


@router.post("/reco/stop/{job_id}")
async def stop(job_id: str, request: Request, client_id: str) -> dict:
    services, context, root, _, _ = dependencies(request, client_id)
    try:
        return await job_response(services, context, root, job_id, stop=True)
    except (KeyError, ValueError, OSError):
        raise HTTPException(404, "The selected reconciliation job is unavailable.") from None


async def _review(request: Request, client_id: str, session_id: str, **arguments) -> dict:
    services, context, _, _, _ = dependencies(request, client_id)
    try:
        return await services.run_file_operation(review_page, services, context, session_id, **arguments)
    except KeyError:
        raise HTTPException(404, "The selected reconciliation review is unavailable.") from None
    except ReviewSessionExpiredError:
        raise HTTPException(410, "This reconciliation review expired. Prepare it again.") from None


@router.get("/reco/review/{session_id}/phase/{phase_id}")
async def phase(session_id: str, phase_id: str, request: Request, client_id: str,
                scope: str = "books", start: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=500)) -> dict:
    return await _review(request, client_id, session_id, phase_id=phase_id, scope=scope, start=start, limit=limit)


@router.get("/reco/review/{session_id}/group/{member_ref}/members")
async def members(session_id: str, member_ref: str, request: Request, client_id: str,
                  scope: str = "books", start: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=500)) -> dict:
    return await _review(request, client_id, session_id, member_ref=member_ref, scope=scope, start=start, limit=limit)
