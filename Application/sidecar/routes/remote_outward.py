"""Owned resources over canonical outward setup, source selection and templates."""
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from Application.business_records.public_projection import public_business_value
from Application.business_workflows.outward_reco_workflow import (
    create_outward_template, inspect_outward_source, select_outward_source, setup_outward,
)
from Application.sidecar.remote_processing_inputs import resolve_input, retain_saved_source
from Application.sidecar.routes.remote_reco import CustomerRequest, dependencies

router = APIRouter()
WORKFLOW = "outward_vs_ewb_einv"


class SourceRequest(CustomerRequest):
    input_id: str
    kind: str
    existing_hashes: list[str] = Field(default_factory=list)
    expected_gstin: str = ""  # compatibility only; the owned customer resolves this value
    period: str = ""


def setup_projection(services, context, root, folder, app_root, fy):
    result = setup_outward(root, folder, app_root, fy).model_dump(mode="json")
    identifiers = {}
    for name in ("gst_portal_ewb", "ewaybill_portal_ewb", "einvoice"):
        public = []
        for source in result[name]:
            path = Path(source["path"])
            descriptor = retain_saved_source(services, context, root, folder, WORKFLOW, path)
            identifiers[str(path.resolve())] = descriptor["input_id"]
            public.append({**public_business_value(source), **descriptor})
        result[name] = public
    # Choices are business-owned; replace only their native resource references.
    choices = []
    for choice in result.pop("file_choices", []):
        choices.append({**public_business_value(choice),
                        "input_ids": [identifiers[str(Path(path).resolve())] for path in choice["paths"]]})
    return {**public_business_value(result), "file_choices": choices}


@router.get("/reco/outward/setup")
async def setup(request: Request, client_id: str, fy: str = "") -> dict:
    services, context, root, folder, app_root = dependencies(request, client_id)
    try:
        return await services.run_file_operation(setup_projection, services, context, root, folder, app_root, fy)
    except (ValueError, OSError, KeyError):
        raise HTTPException(422, "Outward reconciliation setup could not be loaded.") from None


def selected_source(services, context, folder, payload, *, inspect=False, root=None):
    path = resolve_input(services, context, payload.input_id, WORKFLOW, return_source=True)
    operation = inspect_outward_source if inspect else select_outward_source
    arguments = (path, payload.kind, folder, payload.existing_hashes)
    if inspect:
        from Application.business_workflows.outward_reco_workflow import import_outward_source
        from Application.processing.source_files.read_files import read_source_bytes
        key = context.binding, payload.input_id, payload.kind, payload.period
        with services.outward_import_lock:
            result = services.outward_import_results.get(key)
            if result is None:
                result = import_outward_source(root, folder, payload.kind, path.name, read_source_bytes(path),
                                               ",".join(payload.existing_hashes), folder, payload.period)
                if result.file:
                    services.outward_import_results[key] = result
    else:
        result = operation(*arguments)
    public = public_business_value(result.model_dump(mode="json"))
    if public.get("file"):
        public["file"]["input_id"] = retain_saved_source(services, context, root, folder, WORKFLOW, Path(result.file.path))["input_id"] if inspect else payload.input_id
    return public


@router.post("/reco/outward/select-existing")
async def select(payload: SourceRequest, request: Request) -> dict:
    return await _source(payload, request)


@router.post("/reco/outward/inspect")
async def inspect(payload: SourceRequest, request: Request) -> dict:
    return await _source(payload, request, inspect=True)


async def _source(payload, request, *, inspect=False):
    services, context, root, folder, _ = dependencies(request, payload.client_id)
    try:
        return await services.run_file_operation(selected_source, services, context, folder, payload, inspect=inspect, root=root)
    except (ValueError, OSError, KeyError):
        raise HTTPException(422, "The selected outward source is invalid or unavailable.") from None


def published_template(services, context, root, folder):
    path = create_outward_template(root, folder)
    descriptor = retain_saved_source(services, context, root, folder, WORKFLOW, path)
    output = services.outputs.publish(context, uuid4().hex, root, path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return {**descriptor, "outputs": [output.descriptor()]}


@router.post("/reco/outward/ewb-template")
async def template(payload: CustomerRequest, request: Request) -> dict:
    services, context, root, folder, _ = dependencies(request, payload.client_id)
    try:
        return await services.run_file_operation(published_template, services, context, root, folder)
    except (ValueError, OSError):
        raise HTTPException(422, "The EWB template could not be created.") from None
