"""Explicit browser admission shared by the gateway and sidecar authentication."""
from __future__ import annotations

import re
from dataclasses import dataclass

TRANSFER_PERMISSION_HEADER = "x-fulminate-transfer-permission"
REMOTE_PRINCIPAL_HEADER = "x-fulminate-remote-principal"
AUTH_BODY_LIMIT_BYTES = 64 * 1024
DEFAULT_REMOTE_JSON_BODY_LIMIT_BYTES = 1024 * 1024
# The existing PDF batch allowance is the outer ceiling. The transfer service
# applies the smaller signed slot limit and the workflow's file/batch limits.
REMOTE_TRANSFER_BODY_LIMIT_BYTES = 5 * 1024 * 1024 * 1024
# Search can send a reviewed spreadsheet's GSTIN column as JSON (up to an Excel column).
SEARCH_TP_JSON_BODY_LIMIT_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class RemoteRoute:
    route_id: str
    method: str
    path: str
    mutation: bool = False
    body_limit: int = DEFAULT_REMOTE_JSON_BODY_LIMIT_BYTES
    response_mode: str = "json"
    transfer_permission: bool = False
    discard_body: bool = False

    def matches(self, method: str, path: str) -> bool:
        parts = re.split(r"(\{[a-z_]+\})", self.path)
        pattern = "".join(r"[^/\\\x00-\x20]+" if part.startswith("{") else re.escape(part) for part in parts)
        return method == self.method and re.fullmatch(pattern, path) is not None


REMOTE_ROUTES = (
    RemoteRoute("gstr9-workbook", "POST", "/api/gstr9-workbook/upload", True, 50 * 1024 * 1024 + 1024 * 1024),
    RemoteRoute("storage-status", "GET", "/api/remote/storage/status"),
    RemoteRoute("app-login", "POST", "/api/app-auth/login", True, AUTH_BODY_LIMIT_BYTES),
    RemoteRoute("app-me", "GET", "/api/app-auth/me"),
    RemoteRoute("app-logout", "POST", "/api/app-auth/logout", True, AUTH_BODY_LIMIT_BYTES, discard_body=True),
    RemoteRoute("app-change-initial-password", "POST", "/api/app-auth/change-initial-password", True, AUTH_BODY_LIMIT_BYTES),
    RemoteRoute("app-users", "GET", "/api/app-auth/users"),
    RemoteRoute("app-user-create", "POST", "/api/app-auth/users", True, AUTH_BODY_LIMIT_BYTES),
    RemoteRoute("app-user-update", "PATCH", "/api/app-auth/users/{user_id}", True, AUTH_BODY_LIMIT_BYTES),
    RemoteRoute("app-user-grants", "GET", "/api/app-auth/users/{user_id}/grants"),
    RemoteRoute("app-user-grants-update", "PUT", "/api/app-auth/users/{user_id}/grants", True, AUTH_BODY_LIMIT_BYTES),
    RemoteRoute("app-user-disable", "POST", "/api/app-auth/users/{user_id}/disable", True, AUTH_BODY_LIMIT_BYTES, discard_body=True),
    RemoteRoute("operation-recovery", "GET", "/api/remote/operations"),
    RemoteRoute("operation-cancel", "POST", "/api/remote/activity/{activity_id}/cancel", True, discard_body=True),
    RemoteRoute("runtime", "GET", "/api/remote/runtime"),
    RemoteRoute("health", "GET", "/api/remote/health"),
    RemoteRoute("clients", "GET", "/api/remote/clients"),
    RemoteRoute("upcoming", "GET", "/api/upcoming"),
    RemoteRoute("notices-upcoming", "GET", "/api/notices/upcoming"),
    RemoteRoute("notices-upcoming-saved", "GET", "/api/notices/upcoming/saved"),
    RemoteRoute("notices-upcoming-client", "GET", "/api/notices/upcoming/client"),
    RemoteRoute("modules", "GET", "/api/remote/modules"),
    RemoteRoute("settings", "GET", "/api/remote/settings/global"),
    RemoteRoute("settings-update", "PUT", "/api/remote/settings/global", True),
    RemoteRoute("segments", "GET", "/api/remote/segments"),
    RemoteRoute("browser-mode", "GET", "/api/remote/browser/mode"),
    RemoteRoute("activity", "GET", "/api/remote/activity"),
    RemoteRoute("downloads-matrix", "POST", "/api/remote/downloads/matrix", True),
    RemoteRoute("downloads-sync", "POST", "/api/remote/downloads/sync", True),
    RemoteRoute("return-coverage", "POST", "/api/remote/return-import/coverage", True),
    RemoteRoute("activity-events", "GET", "/api/remote/activity/events", response_mode="sse"),
    RemoteRoute("download-permission", "POST", "/api/remote/files/{file_id}/download-permission", True),
    RemoteRoute("download", "GET", "/api/remote/transfer/download", response_mode="file", transfer_permission=True),
    RemoteRoute("upload-create", "POST", "/api/remote/uploads", True),
    RemoteRoute("upload-permission", "POST", "/api/remote/uploads/{upload_id}/files/{slot_id}/permission", True, discard_body=True),
    RemoteRoute("upload-bytes", "POST", "/api/remote/transfer/upload", True, REMOTE_TRANSFER_BODY_LIMIT_BYTES, transfer_permission=True),
    RemoteRoute("upload-status", "GET", "/api/remote/uploads/{upload_id}"),
    RemoteRoute("upload-review", "POST", "/api/remote/uploads/{upload_id}/review", True, discard_body=True),
    RemoteRoute("upload-execute", "POST", "/api/remote/uploads/{upload_id}/execute", True),
    RemoteRoute("upload-cancel", "DELETE", "/api/remote/uploads/{upload_id}", True, discard_body=True),
    RemoteRoute("processing-input-authorize", "POST", "/api/remote/processing/inputs/authorize", True),
    RemoteRoute("processing-input-retain", "POST", "/api/remote/processing/inputs/{upload_id}/retain", True),
    RemoteRoute("portal-login", "POST", "/api/remote/portal/login", True),
    RemoteRoute("portal-login-status", "GET", "/api/remote/portal/login/{job_id}"),
    RemoteRoute("portal-login-continue", "POST", "/api/remote/portal/login/{job_id}/continue", True, discard_body=True),
    RemoteRoute("portal-login-retry", "POST", "/api/remote/portal/login/{job_id}/retry", True, discard_body=True),
    RemoteRoute("portal-login-cancel", "POST", "/api/remote/portal/login/{job_id}/cancel", True, discard_body=True),
    RemoteRoute("portal-session-status", "GET", "/api/remote/portal/sessions/{portal_id}/status"),
    RemoteRoute("portal-profile-status", "GET", "/api/remote/portal/sessions/{portal_id}/profile-requirement"),
    RemoteRoute("portal-download-start", "POST", "/api/remote/portal/downloads", True),
    RemoteRoute("portal-download-status", "GET", "/api/remote/portal/downloads/{job_id}"),
    RemoteRoute("portal-download-stop", "POST", "/api/remote/portal/downloads/{job_id}/stop", True, discard_body=True),
    RemoteRoute("portal-download-filing-decision", "POST", "/api/remote/portal/downloads/{job_id}/filing-decision", True),
    RemoteRoute("ledger-export", "POST", "/api/remote/portal/ledgers/export", True),
    RemoteRoute("ledger-status", "GET", "/api/remote/portal/ledgers/export/{job_id}"),
    RemoteRoute("pdf-password-defaults", "GET", "/api/remote/utilities/pdf-password/defaults"),
    RemoteRoute("pdf-password-execute", "POST", "/api/remote/uploads/{upload_id}/pdf-password/execute", True),
    RemoteRoute("search-review", "POST", "/api/remote/utilities/search-tp/review", True, SEARCH_TP_JSON_BODY_LIMIT_BYTES),
    RemoteRoute("search-start", "POST", "/api/remote/utilities/search-tp/start", True, SEARCH_TP_JSON_BODY_LIMIT_BYTES),
    RemoteRoute("search-status", "GET", "/api/remote/utilities/search-tp/job/{job_id}"),
    RemoteRoute("search-cancel", "POST", "/api/remote/utilities/search-tp/job/{job_id}/cancel", True, discard_body=True),
    RemoteRoute("reco-setup", "GET", "/api/remote/reco/setup"),
    RemoteRoute("reco-settings", "POST", "/api/remote/reco/save-settings", True),
    RemoteRoute("reco-template", "POST", "/api/remote/reco/template", True),
    RemoteRoute("reco-inspect", "POST", "/api/remote/reco/purchase-import/inspect", True),
    RemoteRoute("reco-tally", "POST", "/api/remote/reco/tally-import", True),
    RemoteRoute("reco-prepare", "POST", "/api/remote/reco/prepare-job", True),
    RemoteRoute("reco-run", "POST", "/api/remote/reco/run-job", True),
    RemoteRoute("reco-status", "GET", "/api/remote/reco/job/{job_id}"),
    RemoteRoute("reco-stop", "POST", "/api/remote/reco/stop/{job_id}", True, discard_body=True),
    RemoteRoute("reco-review-phase", "GET", "/api/remote/reco/review/{session_id}/phase/{phase_id}"),
    RemoteRoute("reco-review-members", "GET", "/api/remote/reco/review/{session_id}/group/{member_ref}/members"),
    RemoteRoute("conso-start", "POST", "/api/remote/conso/run-job", True),
    RemoteRoute("conso-status", "GET", "/api/remote/conso/job/{job_id}"),
    RemoteRoute("conso-action", "POST", "/api/remote/conso/job/{job_id}/missing-action", True),
    RemoteRoute("outward-setup", "GET", "/api/remote/reco/outward/setup"),
    RemoteRoute("outward-select", "POST", "/api/remote/reco/outward/select-existing", True),
    RemoteRoute("outward-inspect", "POST", "/api/remote/reco/outward/inspect", True),
    RemoteRoute("outward-template", "POST", "/api/remote/reco/outward/ewb-template", True),
    RemoteRoute("reco-saved-input", "POST", "/api/remote/reco/input/select-existing", True),
    RemoteRoute("annual-8a-list", "POST", "/api/remote/reco/8a/list", True),
    RemoteRoute("annual-8a-save", "POST", "/api/remote/reco/8a/save", True),
    RemoteRoute("annual-8a-release", "POST", "/api/remote/reco/8a/release", True),
    RemoteRoute("portal-profile-sync", "POST", "/api/remote/portal/sessions/{portal_id}/profile-sync", True, discard_body=True),
    RemoteRoute("portal-profile-sync-status", "GET", "/api/remote/portal/sessions/{portal_id}/profile-sync"),
    RemoteRoute("activity-outputs", "GET", "/api/remote/activity/{activity_id}/outputs"),
    RemoteRoute("activity-notifications-read", "POST", "/api/remote/activity/notifications/read", True),
)


def admitted_remote_route(method: str, path: str) -> RemoteRoute | None:
    """Reject path ambiguity rather than relying on framework normalization."""
    if "%" in path or "\\" in path or "//" in path or any(ord(char) < 32 for char in path):
        return None
    return next((route for route in REMOTE_ROUTES if route.matches(method, path)), None)
