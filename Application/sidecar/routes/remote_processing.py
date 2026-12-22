"""Direct processing uploads use the existing private byte-transfer endpoint."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from Application.sidecar.remote_processing_inputs import (
    InputAuthorizeRequest, InputRetainRequest, authorize_inputs, retain_inputs,
)
from Application.processing.source_files.file_access import SourceFileInUseError
from Application.processing.source_files.xlsx_workbook import InvalidXlsxError
from Application.sidecar.remote_services import remote_services

router = APIRouter()


@router.post("/processing/inputs/authorize")
async def authorize(payload: InputAuthorizeRequest, request: Request) -> dict:
    from Application.sidecar.routes.remote import selected_customer
    root, _ = selected_customer(request, payload.client_id)
    services = remote_services(request)
    try:
        return await asyncio.to_thread(authorize_inputs, services,
                                       services.context(request, payload.client_id), root, payload)
    except (ValueError, OSError):
        raise HTTPException(422, "The selected files could not be authorized for processing.") from None


@router.post("/processing/inputs/{upload_id}/retain")
async def retain(upload_id: str, payload: InputRetainRequest, request: Request) -> dict:
    from Application.sidecar.routes.remote import selected_customer
    root, _ = selected_customer(request, payload.client_id)
    services = remote_services(request)
    context = services.context(request, payload.client_id)
    try:
        return await services.execute(context, upload_id, payload.workflow,
                                      {"workflow": payload.workflow},
                                      lambda paths: retain_inputs(services, context, root, payload.workflow, paths))
    except (InvalidXlsxError, SourceFileInUseError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ValueError, OSError):
        raise HTTPException(409, "Inputs could not be retained. Check upload status before selecting files again.") from None
