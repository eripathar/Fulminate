from __future__ import annotations

import base64
import json
import mimetypes
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from loguru import logger
from Application.browser_core.client_profile_photos import load_verified_contact_photo_data_urls
from Application.credentials.crypto import CredentialError
from Application.credentials.service import (
    CredentialService,
    DuplicateConfirmationRequired,
    StaleRecordVersion,
    get_credential_service,
)
from Application.path_layout import client_photo_path, client_profile_history_path, client_profile_path
from Application.processing.clients.folders import ensure_client_folder_for_gstin, resolve_existing_folder_for_gstin
from Application.processing.ingestion.discovery import detect_fy_folders
from Application.sidecar.change_stream import change_stream
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.security import CallerIdentity, require_scope
from Application.security.authentication.routes import UserIdentity, admin_user, client_listing_user, current_user
from Application.security.authorization.service import filter_clients, require_client_access

router = APIRouter(tags=["clients"])


def _value(payload: dict, canonical: str, *aliases: str) -> str:
    for key in (canonical, *aliases):
        if key in payload:
            return str(payload.get(key) or "")
    return ""


def _photo_data_url(gstin_folder: str) -> str:
    if not gstin_folder:
        return ""
    try:
        path = client_photo_path(resolve_default_download_dir(resolve_app_root()), gstin_folder)
        raw = path.read_bytes() if path.is_file() else b""
        if not raw:
            return ""
        mime, _unused = mimetypes.guess_type(str(path))
        return f"data:{mime or 'image/jpeg'};base64,{base64.b64encode(raw).decode('ascii')}"
    except OSError:
        return ""


def _profile_snapshot_for_response(profile: object) -> dict | None:
    """Return only the fields the client profile screen is allowed to display."""
    if not isinstance(profile, dict):
        return None
    identity = profile.get("identity") if isinstance(profile.get("identity"), dict) else {}
    jurisdiction = profile.get("jurisdiction") if isinstance(profile.get("jurisdiction"), dict) else {}
    contacts = profile.get("contacts") if isinstance(profile.get("contacts"), dict) else {}
    places = profile.get("places_of_business") if isinstance(profile.get("places_of_business"), dict) else {}
    return {
        "collected_at_utc": profile.get("collected_at_utc"),
        "identity": {key: identity.get(key) for key in (
            "gstin", "legal_name", "trade_name", "taxpayer_type", "constitution_of_business", "registration_date", "status",
        )},
        "jurisdiction": {key: jurisdiction.get(key) for key in ("centre", "state")},
        "contacts": {
            "promoters_partners": contacts.get("promoters_partners") if isinstance(contacts.get("promoters_partners"), list) else [],
            "authorized_signatories": contacts.get("authorized_signatories") if isinstance(contacts.get("authorized_signatories"), list) else [],
        },
        "places_of_business": {
            "declared": places.get("declared") if isinstance(places.get("declared"), list) else [],
            "geocoded": places.get("geocoded") if isinstance(places.get("geocoded"), list) else [],
        },
    }


def _read_profile_history(history_path) -> list[dict]:
    if not history_path.is_file():
        return []
    snapshots: list[dict] = []
    try:
        for line in history_path.read_text(encoding="utf-8").splitlines():
            try:
                snapshot = _profile_snapshot_for_response(json.loads(line))
            except (TypeError, ValueError):
                continue
            if snapshot is not None:
                snapshots.append(snapshot)
    except OSError:
        return []
    return snapshots


def _decorate_client(client: dict) -> dict:
    logins = list(client.get("logins", []))
    by_portal = {item["portal_type"]: item for item in logins}
    gst = by_portal.get("GST", {})
    income_tax = by_portal.get("IT", {})
    tds = by_portal.get("TDS", {})
    gstin = str(gst.get("identifier_value", ""))
    username = str(gst.get("username", "") or income_tax.get("username", "") or tds.get("username", ""))
    name = str(client.get("name", ""))
    folder = ensure_client_folder_for_gstin(resolve_default_download_dir(resolve_app_root()), gstin, name) if gstin else ""
    return {
        **client,
        "username": username,
        "GST_username": str(gst.get("username", "")),
        "gstin": gstin,
        "it_login": str(income_tax.get("username", "")),
        "it_tds_login": str(tds.get("username", "")),
        "has_password": bool(gst.get("has_password", False)),
        "has_income_tax_credentials": bool(income_tax.get("has_password", False)),
        "has_tds_credentials": bool(tds.get("has_password", False)),
        "display_name": f"{name} ({username})" if name and username else name or username,
        "gstin_folder": folder,
        "available_fys": detect_fy_folders(resolve_default_download_dir(resolve_app_root()), folder) if folder else [],
        "client_photo_data_url": _photo_data_url(folder),
    }


def _handle_credential_error(exc: Exception) -> None:
    if isinstance(exc, StaleRecordVersion):
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc
    if isinstance(exc, DuplicateConfirmationRequired):
        raise HTTPException(
            status_code=409,
            detail={
                "code": exc.code,
                "message": str(exc),
                "warnings": exc.warnings,
                "confirmation_token": exc.confirmation_token,
                "confirmation_key": exc.confirmation_key,
            },
        ) from exc
    if isinstance(exc, KeyError):
        raise HTTPException(status_code=404, detail="Client or login not found.") from exc
    if isinstance(exc, (ValueError, CredentialError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise exc


@router.get("/clients", response_model=None)
def list_clients(
    portal_type: str | None = Query(default=None),
    segment: str | None = Query(default=None),
    _caller: CallerIdentity = Depends(require_scope("clients:read")),
    user: UserIdentity | None = Depends(client_listing_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    resolve_default_download_dir(resolve_app_root()).mkdir(parents=True, exist_ok=True)
    clients = service.list_clients(portal_type=portal_type, segment=segment)
    clients = clients if user is None else filter_clients(user, clients, service.database)
    return {
        "clients": [_decorate_client(dict(item)) for item in clients],
        "default_download_dir": str(resolve_default_download_dir(resolve_app_root())),
    }


@router.get("/filing-status/clients", response_model=None)
def filing_status_clients(
    segments: list[str] = Query(default=[]),
    include_unsegmented: bool = Query(default=False),
    _caller: CallerIdentity = Depends(require_scope("clients:read")),
    user: UserIdentity = Depends(current_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    clients = filter_clients(user, service.list_clients(portal_type="GST"), service.database)
    available = sorted({name for client in clients for name in client.get("segments", [])}, key=str.casefold)
    selected = {name.strip().casefold() for name in segments if name.strip()}
    keys: list[str] = []
    for client in clients:
        client_segments = client.get("segments", [])
        matches_segment = bool(selected.intersection(name.casefold() for name in client_segments))
        matches_unsegmented = include_unsegmented and not client_segments
        if (selected or include_unsegmented) and not (matches_segment or matches_unsegmented):
            continue
        login = next(item for item in client["logins"] if item["portal_type"] == "GST")
        keys.append(f"{login['username']}|{login['identifier_value']}")
    return {"segments": available, "client_keys": keys}


@router.get("/segments", response_model=None)
def list_segments(
    _caller: CallerIdentity = Depends(require_scope("clients:read")),
    user: UserIdentity = Depends(current_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    if user.role == "admin":
        return {"segments": service.list_segments()}
    allowed_clients = filter_clients(user, service.list_clients(), service.database)
    names = {name for client in allowed_clients for name in client.get("segments", [])}
    return {"segments": [segment for segment in service.list_segments() if segment.get("display_name") in names]}


@router.post("/segments", response_model=None)
def create_segment(
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        return {"segment": service.create_segment(str(payload.get("display_name", "")))}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.patch("/segments/{segment_id}", response_model=None)
def rename_segment(
    segment_id: str,
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        renamed = service.rename_segment(segment_id, str(payload.get("display_name", "")))
        return {"segment": renamed}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.delete("/segments/{segment_id}", response_model=None)
def delete_segment(
    segment_id: str,
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        service.delete_segment(segment_id)
        change_stream.publish(client_access=True)
        return {"deleted": True}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.get("/clients/{client_id}", response_model=None)
def get_client(
    client_id: str,
    _caller: CallerIdentity = Depends(require_scope("clients:read")),
    user: UserIdentity = Depends(current_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        require_client_access(user, client_id, service.database)
        return {"client": _decorate_client(service.get_client(client_id))}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.get("/clients/{client_id}/profile", response_model=None)
def get_client_profile(
    client_id: str,
    _caller: CallerIdentity = Depends(require_scope("clients:read")),
    user: UserIdentity = Depends(current_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    """Read an existing local profile snapshot without triggering a portal refresh."""
    try:
        require_client_access(user, client_id, service.database)
        client = service.get_client(client_id)
        gst_login = next((login for login in client.get("logins", []) if login.get("portal_type") == "GST"), {})
        folder = resolve_existing_folder_for_gstin(resolve_default_download_dir(resolve_app_root()), str(gst_login.get("identifier_value", "")))
        if not folder:
            return {"profile": None, "history": []}
        profile_path = client_profile_path(resolve_default_download_dir(resolve_app_root()), folder)
        try:
            profile = _profile_snapshot_for_response(json.loads(profile_path.read_text(encoding="utf-8"))) if profile_path.is_file() else None
        except (OSError, TypeError, ValueError):
            profile = None
        promoters = profile.get("contacts", {}).get("promoters_partners", []) if isinstance(profile, dict) else []
        return {
            "profile": profile,
            "history": _read_profile_history(client_profile_history_path(resolve_default_download_dir(resolve_app_root()), folder)),
            "contact_photos": load_verified_contact_photo_data_urls(resolve_default_download_dir(resolve_app_root()), folder, promoters if isinstance(promoters, list) else []),
        }
    except Exception as exc:
        _handle_credential_error(exc)
        raise

def _portal_payloads(payload: dict) -> list[dict]:
    gst_username = _value(payload, "GST_username", "gst_username", "username").strip()
    gst_password = _value(payload, "GST_password", "gst_password", "password")
    gstin = _value(payload, "GSTIN", "gstin").strip().upper()
    it_username = _value(payload, "it_login", "itLogin").strip()
    it_password = _value(payload, "it_password", "itPassword")
    pan = _value(payload, "pan", "PAN").strip().upper()
    if not pan:
        pan = (gstin[2:12] if it_username and len(gstin) == 15 else it_username).upper()
    tds_username = _value(payload, "it_tds_login", "itTdsLogin").strip()
    tds_password = _value(payload, "it_tds_password", "itTdsPassword")
    tan = _value(payload, "tan", "TAN").strip().upper() or tds_username.upper()
    candidates = [
        {"portal_type": "GST", "username": gst_username, "password": gst_password, "identifier_value": gstin},
        {"portal_type": "IT", "username": it_username, "password": it_password, "identifier_value": pan},
        {"portal_type": "TDS", "username": tds_username, "password": tds_password, "identifier_value": tan},
    ]
    for item in candidates:
        # An IT-only client may still provide its GSTIN so the PAN can be
        # derived from it. GSTIN by itself is metadata here, not a GST login.
        if item["portal_type"] == "GST" and not item["username"] and not item["password"]:
            continue
        supplied = [bool(item[key]) for key in ("username", "password", "identifier_value")]
        if any(supplied) and not all(supplied):
            raise ValueError(f"Partial {item['portal_type']} credentials are not allowed.")
    return [item for item in candidates if item["username"]]


@router.post("/clients", response_model=None)
def create_client(
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    client_id = ""
    try:
        portals = _portal_payloads(payload)
        if not portals:
            raise ValueError("Enter credentials for at least one section: GST, IT, or TDS.")
        confirmations = payload.get("duplicate_confirmations", {})
        client_id = service.create_client_bundle(
            client_id=_value(payload, "client_id") or None,
            name=_value(payload, "name"),
            mobile=_value(payload, "mobile"),
            email=_value(payload, "email"),
            portals=portals,
            segments=list(payload.get("segments", [])),
            confirmations={str(key): str(value) for key, value in confirmations.items()} if isinstance(confirmations, dict) else {},
        )
        return {"saved": True, "client": _decorate_client(service.get_client(client_id))}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.patch("/clients/{client_id}", response_model=None)
def update_client(
    client_id: str,
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        expected = int(payload.pop("expected_record_version"))
        client = service.update_client(client_id, expected_record_version=expected, **payload)
        change_stream.publish(client_access=True)
        return {"saved": True, "client": _decorate_client(client)}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.put("/clients/{original_username}", response_model=None)
def update_client_compatibility(
    original_username: str,
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    """Temporary username-addressed adapter; new callers must use IDs and versions."""
    logger.info("DEPRECATION_CLIENT_UPDATE_BY_USERNAME")
    try:
        target = next(
            (
                client for client in service.list_clients()
                if any(login["username"] == original_username for login in client["logins"])
            ),
            None,
        )
        if target is None:
            raise KeyError(original_username)
        target = service.update_client(
            target["client_id"],
            expected_record_version=target["record_version"],
            name=_value(payload, "name") or target["name"],
        )
        existing = {login["portal_type"]: login for login in target["logins"]}
        for item in _portal_payloads(payload):
            current = existing.get(item["portal_type"])
            if current is None:
                service.add_login(client_id=target["client_id"], **item)
            else:
                service.update_login(
                    current["login_id"],
                    expected_record_version=current["record_version"],
                    username=item["username"],
                    identifier_value=item["identifier_value"],
                    password=item["password"],
                )
        change_stream.publish(client_access=True)
        return {"saved": True, "client": _decorate_client(service.get_client(target["client_id"]))}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.post("/clients/{client_id}/segments", response_model=None)
def set_client_segments(
    client_id: str,
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        client = service.set_client_segments(
            client_id,
            list(payload.get("segments", [])),
            expected_record_version=int(payload["expected_record_version"]),
        )
        change_stream.publish(client_access=True)
        return {"saved": True, "client": _decorate_client(client)}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.post("/clients/{client_id}/logins", response_model=None)
def add_client_login(
    client_id: str,
    payload: dict = Body(...),
    _caller: CallerIdentity = Depends(require_scope("clients:manage")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    try:
        login_id = service.add_login(client_id=client_id, **payload)
        return {"saved": True, "login": service.get_login(login_id)}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.patch("/client-logins/{login_id}", response_model=None)
def update_login(login_id: str, payload: dict = Body(...), _caller=Depends(require_scope("clients:manage")), _user: UserIdentity = Depends(admin_user), service=Depends(get_credential_service)) -> dict:
    try:
        expected = int(payload.pop("expected_record_version"))
        login = service.update_login(login_id, expected_record_version=expected, **payload)
        change_stream.publish(client_access=True)
        return {"saved": True, "login": login}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.post("/client-logins/{login_id}/disable", response_model=None)
def disable_login(login_id: str, payload: dict = Body(...), _caller=Depends(require_scope("clients:manage")), _user: UserIdentity = Depends(admin_user), service=Depends(get_credential_service)) -> dict:
    try:
        login = service.disable_login(login_id, expected_record_version=int(payload["expected_record_version"]))
        change_stream.publish(client_access=True)
        return {"saved": True, "login": login}
    except Exception as exc:
        _handle_credential_error(exc)
        raise


@router.post("/client-logins/{login_id}/reveal", response_model=None)
def reveal_login_password(
    login_id: str,
    response: Response,
    _caller: CallerIdentity = Depends(require_scope("credentials:reveal")),
    _user: UserIdentity = Depends(admin_user),
    service: CredentialService = Depends(get_credential_service),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        return {"password": service.reveal_password(login_id)}
    except Exception as exc:
        _handle_credential_error(exc)
        raise
