"""Reviewed imports reference owned upload IDs, never source directories."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from Application.sidecar.remote_services import remote_services
from Application.sidecar.remote_return_import import project_review, review_inputs, save_inputs, retain_inputs

router = APIRouter()


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_item_ids: list[str]
    conflict_action: Literal["skip", "replace"] = "skip"
    save: bool = True


@router.post("/uploads/{upload_id}/review")
async def review(upload_id: str, request: Request, client_id: str) -> dict:
    from Application.sidecar.routes.remote import selected_customer
    root, folder = selected_customer(request, client_id)
    services = remote_services(request)
    try:
        result = await services.run_file_operation(services.uploads.read, services.context(request, client_id), upload_id,
            "return-import", lambda paths: review_inputs(root, folder, paths, services.import_arguments[upload_id]))
        return project_review(result, upload_id)
    except (ValueError, KeyError, OSError):
        raise HTTPException(422, "The selected upload is unavailable for review. Check its status and select files again.") from None


@router.post("/uploads/{upload_id}/execute")
async def execute(upload_id: str, payload: ExecuteRequest, request: Request, client_id: str) -> dict:
    from Application.sidecar.routes.remote import selected_customer
    root, folder = selected_customer(request, client_id)
    services = remote_services(request)
    try:
        arguments = services.import_arguments[upload_id]
        selection = payload.model_dump()
        context = services.context(request, client_id)
        def operation(paths):
            if payload.save:
                return save_inputs(root, folder, paths, arguments, selection)
            return retain_inputs(root, folder, paths, arguments, selection, services, context)
        return await services.execute(context, upload_id, "return-import", selection, operation)
    except (ValueError, KeyError, OSError):
        raise HTTPException(409, "The import could not finish. Reconcile upload status before trying again.") from None
