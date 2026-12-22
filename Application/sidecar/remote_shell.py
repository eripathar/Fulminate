"""Explicit browser projections; never serialize desktop result objects wholesale."""
from __future__ import annotations

from pathlib import Path

from Application.credentials.service import CredentialService
from Application.downloads.availability_sync import resolve_gstin_folder
from Application.downloads.index.file_locations import client_folder
from Application.processing.ingestion.discovery import detect_fy_folders
from Application.processing.clients.folders import choose_folder_name_for_client


def customer_folder(service: CredentialService, download_root: Path, client_id: str) -> str:
    customer = service.get_client(client_id)
    if customer.get("status") != "active":
        raise KeyError(client_id)
    gst = next((login for login in customer.get("logins", [])
                if login.get("portal_type") == "GST" and login.get("status") == "active"), {})
    gstin = str(gst.get("identifier_value") or "")
    if not gstin:
        raise ValueError("The selected customer has no active GST login.")
    folder = choose_folder_name_for_client(download_root, gstin, str(customer.get("name") or ""))
    client_folder(download_root, folder)
    return folder


def project_customer(customer: dict, download_root: Path) -> dict:
    by_portal = {item["portal_type"]: item for item in customer.get("logins", [])}
    gst = by_portal.get("GST", {})
    gstin = str(gst.get("identifier_value") or "")
    folder = choose_folder_name_for_client(download_root, gstin, str(customer.get("name") or "")) if gstin else ""
    # Login IDs and business identifiers support existing selection. Usernames,
    # credentials, filesystem roots and session details stay on the runtime machine.
    logins = [{key: item.get(key) for key in (
        "login_id", "portal_type", "identifier_type", "identifier_value", "status",
        "has_password", "record_version", "password_updated_at", "last_successful_login_at",
    )} | {"username": ""} for item in customer.get("logins", [])]
    return {key: customer.get(key) for key in (
        "client_id", "name", "mobile", "email", "record_version", "segments",
    )} | {
        "username": "", "GST_username": "", "it_login": "", "it_tds_login": "",
        "gstin": gstin, "gstin_folder": folder,
        "display_name": str(customer.get("name") or gstin or "Customer"),
        "has_password": bool(gst.get("has_password")),
        "has_income_tax_credentials": bool(by_portal.get("IT", {}).get("has_password")),
        "has_tds_credentials": bool(by_portal.get("TDS", {}).get("has_password")),
        "available_fys": detect_fy_folders(download_root, folder) if folder else [],
        "client_photo_data_url": "", "logins": logins,
    }


def project_matrix(matrix: dict) -> dict:
    """Construct only the matrix fields consumed by the existing browser UI."""
    result = {key: matrix.get(key) for key in (
        "gstin_folder", "groups", "available_actions", "revision", "sync_in_progress",
        "last_synced_at", "index_state", "scan_status", "sysgen_preparation",
    ) if key in matrix}
    # Runtime sync errors may carry local exception text. Use a fixed message.
    result["last_error"] = "Rescan files could not finish. Try again on the runtime machine." if matrix.get("last_error") else ""
    financial_years = []
    for financial_year in matrix.get("financial_years", []):
        fy = {key: financial_year.get(key) for key in ("fy", "label", "column_summaries") if key in financial_year}
        rows = []
        for row in financial_year.get("rows", []):
            cells = {}
            for column, cell in row.get("cells", {}).items():
                projected = {key: cell.get(key) for key in (
                    "state", "actionable", "disabled", "selected", "phase",
                )}
                meta = cell.get("meta")
                projected["meta"] = None if not meta else {
                    "file_count": meta.get("file_count", 0),
                    "files": [{key: file.get(key) for key in (
                        "artifact_id", "file_name", "file_size_bytes", "health_state",
                        "last_seen_at", "deleted_at", "group_complete",
                    )} for file in meta.get("files", [])],
                }
                cells[column] = projected
            rows.append({"period": row.get("period"), "label": row.get("label"), "cells": cells})
        fy["rows"] = rows
        financial_years.append(fy)
    result["financial_years"] = financial_years
    return result
