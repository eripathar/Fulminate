from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, HTTPException, Response, UploadFile
from loguru import logger

from Application.credentials.crypto import CredentialError
from Application.credentials.importer import ClientWorkbookImporter
from Application.sidecar.change_stream import change_stream
from Application.credentials.service import CredentialService, get_credential_service
from Application.credentials.workbook_io import (
    MAX_WORKBOOK_BYTES,
    client_workbook_staging,
    export_workbook_bytes,
    save_workbook_bytes,
    template_workbook_bytes,
)
from Application.sidecar.security import CallerIdentity, require_scope
from Application.security.authentication.routes import admin_user
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir

router = APIRouter(tags=["client-workbooks"], dependencies=[Depends(admin_user)])


def _managed_template_path() -> Path:
    directory = resolve_default_download_dir(resolve_app_root()) / "Imports"
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / "Clients_Template.xlsx"
    suffix = 2
    while candidate.exists():
        candidate = directory / f"Clients_Template_{suffix}.xlsx"
        suffix += 1
    return candidate


def _bad_request(exc: Exception) -> None:
    if isinstance(exc, (ValueError, CredentialError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.exception("Client workbook operation failed: {}", type(exc).__name__)
    raise HTTPException(status_code=500, detail="CLIENT_WORKBOOK_OPERATION_FAILED") from exc


@router.post("/client-imports/uploads", response_model=None)
async def stage_upload(file: UploadFile = File(...), _caller=Depends(require_scope("clients:manage"))) -> dict:
    try:
        return client_workbook_staging.stage_bytes(file.filename or "clients.xlsx", await file.read(MAX_WORKBOOK_BYTES + 1))
    except Exception as exc:
        _bad_request(exc)


@router.post("/client-imports/stage-path", response_model=None)
def stage_path(payload: dict = Body(...), _caller=Depends(require_scope("clients:manage"))) -> dict:
    try:
        return client_workbook_staging.stage_path(Path(str(payload.get("source_path", ""))))
    except Exception as exc:
        _bad_request(exc)


@router.delete("/client-imports/uploads/{staging_id}", status_code=204)
def remove_upload(staging_id: str, _caller=Depends(require_scope("clients:manage"))) -> Response:
    client_workbook_staging.remove(staging_id)
    return Response(status_code=204)


def _source(payload: dict) -> tuple[str, Path, str]:
    staging_id = str(payload.get("staging_id", ""))
    if not staging_id:
        staged = client_workbook_staging.stage_path(Path(str(payload.get("source_path", ""))))
        staging_id = staged["staging_id"]
    return staging_id, client_workbook_staging.resolve(staging_id), client_workbook_staging.filename(staging_id)


@router.post("/client-imports/dry-run", response_model=None)
def dry_run(payload: dict = Body(...), _caller=Depends(require_scope("clients:manage")), service=Depends(get_credential_service)) -> dict:
    try:
        staging_id, source, filename = _source(payload)
        result = ClientWorkbookImporter(service).dry_run(source, display_filename=filename)
        rows = [{key: value for key, value in row.items() if key != "receipt_fingerprint"} for row in result["rows"]]
        return {**result, "rows": rows, "staging_id": staging_id}
    except Exception as exc:
        _bad_request(exc)


@router.post("/client-imports/commit", response_model=None)
def commit(payload: dict = Body(...), _caller=Depends(require_scope("clients:manage")), service=Depends(get_credential_service)) -> dict:
    try:
        staging_id, source, filename = _source(payload)
        result = ClientWorkbookImporter(service).commit(
            source, expected_hash=str(payload.get("expected_hash", "")),
            acknowledgements={int(key): str(value) for key, value in dict(payload.get("acknowledgements", {})).items()},
            mode=str(payload.get("mode", "all")), display_filename=filename,
        )
        change_stream.publish(client_access=True)
        client_workbook_staging.remove(staging_id)
        return result
    except Exception as exc:
        _bad_request(exc)


def _response(data: bytes, filename: str) -> Response:
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store",
    })


@router.post("/client-workbooks/template", response_model=None)
def template(payload: dict = Body(default={}), _caller=Depends(require_scope("clients:manage"))):
    data = template_workbook_bytes()
    destination = str(payload.get("destination_path", ""))
    if payload.get("managed") is True:
        saved = save_workbook_bytes(data, _managed_template_path())
        return {
            "saved": True,
            "filename": saved.name,
            "stored_path": str(saved),
            "cleanup_id": client_workbook_staging.register_managed_template(saved),
        }
    return {"saved": True, "filename": save_workbook_bytes(data, Path(destination)).name} if destination else _response(data, "Fulminate_Client_Template.xlsx")


@router.delete("/client-workbooks/template/managed/{cleanup_id}", response_model=None)
def delete_managed_template(cleanup_id: str, _caller=Depends(require_scope("clients:manage"))) -> dict:
    return {"deleted": client_workbook_staging.delete_managed_template(cleanup_id)}


@router.post("/client-workbooks/export", response_model=None)
def export(payload: dict = Body(...), caller: CallerIdentity = Depends(require_scope("clients:manage")), service: CredentialService = Depends(get_credential_service), _admin=Depends(admin_user)):
    if payload.get("include_passwords") is not True or payload.get("confirmed") is not True:
        raise HTTPException(status_code=400, detail="PLAINTEXT_EXPORT_CONFIRMATION_REQUIRED")
    client_count = 0
    try:
        data, client_count = export_workbook_bytes(service, include_passwords=True)
        destination = str(payload.get("destination_path", ""))
        result = {"saved": True, "filename": save_workbook_bytes(data, Path(destination)).name, "client_count": client_count} if destination else _response(data, "Fulminate_Clients.xlsx")
        logger.info("Credential workbook export result=success caller_type={} client_count={}", caller.caller_type, client_count)
        return result
    except Exception:
        logger.warning("Credential workbook export result=failure caller_type={} client_count={} reason=EXPORT_FAILED", caller.caller_type, client_count)
        raise
