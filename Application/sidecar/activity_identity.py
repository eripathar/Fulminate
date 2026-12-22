from __future__ import annotations

from typing import Any

from Application.business_rules.gstin_validation import normalize_gstin
from Application.credentials.service import get_credential_service
from Application.processing.clients.folders import extract_gstin_from_folder
from Application.sidecar.session_store import get_session_target


def attach_safe_job_identity(job: dict[str, Any]) -> None:
    """Resolve legacy job identity once without exposing a tax identifier."""
    if job.get("_activity_identity_resolved"):
        return
    client_id = str(job.get("client_id") or "")
    login_id = str(job.get("login_id") or "")
    portal_type = str(job.get("portal_type") or "").upper()
    session_target = get_session_target(str(job.get("session_id") or ""))
    if session_target is not None:
        client_id, login_id, portal_type = session_target

    service = get_credential_service()
    client = None
    if client_id:
        try:
            client = service.get_client(client_id)
        except KeyError:
            client = None
    if client is None:
        expected = normalize_gstin(job.get("gstin")) or normalize_gstin(
            extract_gstin_from_folder(str(job.get("gstin_folder") or ""))
        )
        if expected:
            client = next(
                (
                    item for item in service.list_clients(portal_type="GST")
                    if any(
                        normalize_gstin(login.get("identifier_value")) == expected
                        for login in item.get("logins", ())
                        if login.get("portal_type") == "GST" and login.get("status") == "active"
                    )
                ),
                None,
            )
    if client is not None:
        job["client_id"] = str(client.get("client_id") or client_id)
        job["safe_client_label"] = str(client.get("name") or "Saved client")
        job["portal_type"] = portal_type or "GST"
        if login_id:
            job["login_id"] = login_id
    job["_activity_identity_resolved"] = True
