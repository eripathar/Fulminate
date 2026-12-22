"""Host-only file selection for a pending MCP Purchase Reco request."""
import asyncio
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from Application.sidecar.security import require_scope, require_task_approval_access
from Application.sidecar.task_access import require_task_access
from Application.sidecar.temp_cleanup import temp_directory
from Application.sidecar.upload_limits import save_purchase_upload
from Application.storage_cleanup import remove_tree
from Application.storage_paths import private_directory


router = APIRouter(dependencies=[Depends(require_scope("ui:ordinary"))])


@router.post("/processing/purchase-register")
async def supply_purchase_register(request: Request, task_id: str = Form(...), file: UploadFile = File(...)):
    if request.state.caller_identity.caller_type not in {"tauri", "browser_dev"}:
        raise HTTPException(403, "Select the register in Fulminate on the host PC.")
    await require_task_approval_access(request, task_id)
    record = await require_task_access(request, task_id)
    runtime = request.app.state.tool_runtime
    targets = await runtime.store.list_task_targets(task_id)
    if record.tool_ref != "reconciliation@1" or len(targets) != 1:
        raise HTTPException(404, "Purchase Reco request not found.")
    client_id = targets[0]["client_id"]
    try:
        job = await runtime.handlers.owned_processing(record, task_id, client_id)
    except (LookupError, ValueError):
        raise HTTPException(404, "Purchase Reco request not found.") from None
    if "purchase_register" not in job.questions:
        raise HTTPException(409, "This request is no longer waiting for a register.")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".xlsx", ".xls", ".csv"}:
        raise HTTPException(422, "Select an Excel or CSV purchase register.")
    root = private_directory(temp_directory("reco-imports") / "mcp-processing")
    directory = root / uuid4().hex
    directory.mkdir(parents=True)
    workbook = directory / ("purchase-register" + suffix)
    attached = False
    try:
        await save_purchase_upload(file, workbook)
        if suffix != ".csv":
            from Application.processing.source_files.xlsx_workbook import InvalidXlsxError, xlsx_sheet_names

            try:
                await asyncio.to_thread(xlsx_sheet_names, workbook)
            except InvalidXlsxError as exc:
                raise HTTPException(422, str(exc)) from exc
        await require_task_approval_access(request, task_id)
        await runtime.handlers.owned_processing(record, task_id, client_id)
        job.attach_purchase_files(workbook, directory)
        attached = True
    except (LookupError, ValueError):
        raise HTTPException(409, "This request is no longer waiting for a register.") from None
    finally:
        if not attached:
            await asyncio.to_thread(remove_tree, directory, boundary=root)
    return {"accepted": True}
