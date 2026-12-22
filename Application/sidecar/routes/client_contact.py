"""Client Profile contact person: one manually maintained communication contact per client."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from Application.browser_core.contact_person_store import (
    delete_contact_person,
    read_contact_person,
    write_contact_person,
)
from Application.credentials.service import CredentialService, get_credential_service
from Application.processing.clients.folders import ensure_client_folder_for_gstin, resolve_existing_folder_for_gstin
from Application.security.authentication.routes import UserIdentity, admin_user, current_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.client_access import validate_folder_path
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.routes.clients import _handle_credential_error
from Application.sidecar.security import CallerIdentity, require_scope

router = APIRouter(tags=["clients"])


def _client_folder(service: CredentialService, client_id: str, *, create: bool) -> tuple[object, str]:
    client = service.get_client(client_id)
    login = next((item for item in client.get("logins", []) if item.get("portal_type") == "GST"), {})
    gstin = str(login.get("identifier_value", "")).strip().upper()
    if not gstin:
        raise HTTPException(409, "A contact person needs a client with a GSTIN.")
    base_dir = resolve_default_download_dir(resolve_app_root())
    folder = resolve_existing_folder_for_gstin(base_dir, gstin)
    if not folder and create:
        folder = ensure_client_folder_for_gstin(base_dir, gstin, str(client.get("name") or ""))
    if folder:
        validate_folder_path(base_dir, folder)
    return base_dir, folder or ""


@router.get("/clients/{client_id}/contact-person", response_model=None)
def get_contact_person(
    client_id: str,
    _caller: CallerIdentity = Depends(require_scope("clients:read")),
    user: UserIdentity = Depends(current_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        require_client_access(user, client_id, service.database)
        base_dir, folder = _client_folder(service, client_id, create=False)
        return {"contact": read_contact_person(base_dir, folder) if folder else None}
    except HTTPException:
        raise
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.put("/clients/{client_id}/contact-person", response_model=None)
def save_contact_person(
    client_id: str,
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        require_client_access(user, client_id, service.database)
        base_dir, folder = _client_folder(service, client_id, create=True)
        if not folder:
            raise HTTPException(409, "Could not find or create this client's folder.")
        return {"saved": True, "contact": write_contact_person(base_dir, folder, payload)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.delete("/clients/{client_id}/contact-person", response_model=None)
def remove_contact_person(
    client_id: str,
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        require_client_access(user, client_id, service.database)
        base_dir, folder = _client_folder(service, client_id, create=False)
        if folder:
            delete_contact_person(base_dir, folder)
        return {"removed": True}
    except HTTPException:
        raise
    except Exception as exc:
        _handle_credential_error(exc)
        raise
