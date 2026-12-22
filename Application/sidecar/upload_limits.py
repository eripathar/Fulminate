"""Receive-time budgets for existing local multipart workflows."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
import re

from fastapi import HTTPException, UploadFile
from Application.processing.source_files.read_files import MAX_SOURCE_BYTES

from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from Application.sidecar.remote_manifest import AUTH_BODY_LIMIT_BYTES, admitted_remote_route

RETURN_IMPORT_BATCH_BYTES = 500 * 1024 * 1024
MULTIPART_OVERHEAD_BYTES = 1024 * 1024
UPLOAD_CHUNK_BYTES = 1024 * 1024
GSTR9_PDF_BYTES = 25 * 1024 * 1024
GSTR9_8A_PARTS = 10  # Table 8A Excel parts in one GSTR-9 working paper
GSTR9_2B_FILES = 60  # GSTR-2B JSON files (19 months, split downloads included) in one GSTR-9 working paper
# Two PDFs plus the Table 8A and GSTR-2B files, which share the annual 8A reconciliation's source limit.
GSTR9_WORKBOOK_UPLOAD_BYTES = 2 * GSTR9_PDF_BYTES + MAX_SOURCE_BYTES


async def save_purchase_upload(file: UploadFile, target: Path) -> None:
    total = 0
    created = False
    try:
        with target.open("xb") as output:
            created = True
            while chunk := await file.read(UPLOAD_CHUNK_BYTES):
                total += len(chunk)
                if total > MAX_SOURCE_BYTES:
                    raise HTTPException(413, "The purchase upload exceeds the 500 MB size limit.")
                output.write(chunk)
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise


def local_upload_budgets() -> dict[str, int]:
    # Reuse the owners' limits rather than changing workflow policy.
    from Application.credentials.workbook_io import MAX_WORKBOOK_BYTES
    from Application.processing.source_files.read_files import MAX_SOURCE_BYTES
    from Application.sidecar.routes.client_backups import MAX_UPLOAD_BYTES
    from Application.sidecar.routes.self_invoice_utilities import MAX_WORKBOOK_BYTES as SELF_INVOICE_BYTES
    from Application.sidecar.routes.utilities import MAX_PDF_BATCH_BYTES

    from Application.sidecar.routes.search_tp_review import SEARCH_TP_MAX_FILE_BYTES

    return {
        "/api/gstr9-workbook/upload": GSTR9_WORKBOOK_UPLOAD_BYTES,
        "/api/search-tp/review": SEARCH_TP_MAX_FILE_BYTES,
        "/api/utilities/compare-files/jobs/upload": RETURN_IMPORT_BATCH_BYTES,
        "/api/return-import/review-upload": RETURN_IMPORT_BATCH_BYTES,
        "/api/utilities/pdf-password/remove-uploads": MAX_PDF_BATCH_BYTES,
        "/api/utilities/self-invoices/preflight-upload": SELF_INVOICE_BYTES,
        "/api/utilities/self-invoices/generate-upload": SELF_INVOICE_BYTES,
        "/client-imports/uploads": MAX_WORKBOOK_BYTES,
        "/client-backups/uploads": MAX_UPLOAD_BYTES,
        "/api/reco/outward/upload": MAX_SOURCE_BYTES,
        "/api/reco/input/upload": MAX_SOURCE_BYTES,
        "/api/reco/books/8a/upload": MAX_SOURCE_BYTES,
        "/api/reco/share/load": MAX_SOURCE_BYTES,
        "/api/reco/upload-input": MAX_SOURCE_BYTES,
        "/api/tools/processing/purchase-register": MAX_SOURCE_BYTES,
        "/api/mcp/purchase-reco/attachments": MAX_SOURCE_BYTES,
    }


class UploadBodyLimitMiddleware:
    """Stop oversized streams before the multipart parser stores more bytes."""

    def __init__(self, app: ASGIApp, *, budgets: Mapping[str, int]) -> None:
        self.app = app
        self.budgets = dict(budgets)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path, method = scope["path"], scope["method"]
        caller_type = getattr(scope.get("state", {}).get("caller_identity"), "caller_type", "")
        remote_route = admitted_remote_route(method, path) if caller_type in {"remote_browser", "full_development"} else None
        detail = "Request exceeds the workflow limit."
        limit = None
        if path.startswith("/api/app-auth/") and method in {"POST", "PATCH", "PUT"}:
            limit, detail = AUTH_BODY_LIMIT_BYTES, "Account request exceeds the size limit."
        elif remote_route is not None:
            limit = remote_route.body_limit
        elif method == "POST":
            budget = self.budgets.get(path)
            if re.fullmatch(r"/api/(?:annual-package|preparation-package)/jobs/[^/]+/gstr9-pdf", path):
                budget = GSTR9_PDF_BYTES
            if budget is not None:
                limit, detail = budget + MULTIPART_OVERHEAD_BYTES, "The upload exceeds this workflow's size limit."
        if limit is None:
            await self.app(scope, receive, send)
            return
        response = JSONResponse(status_code=413, content={"detail": detail})
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    if int(value) > limit:
                        await response(scope, receive, send)
                        return
                except ValueError:
                    pass  # Actual received bytes remain authoritative.
        received = 0
        exceeded = False

        async def bounded_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    # Starlette closes parser-created spools for this exception.
                    raise MultiPartException(detail)
            return message

        async def bounded_send(message: Message) -> None:
            if not exceeded:
                await send(message)

        try:
            if remote_route is not None and remote_route.discard_body:
                # These handlers do not read a body. Enforce their limit before
                # running the action, without keeping unused bytes in memory.
                while True:
                    message = await bounded_receive()
                    if message["type"] == "http.disconnect":
                        return
                    if not message.get("more_body", False):
                        break
                await self.app(scope, receive, bounded_send)
            else:
                await self.app(scope, bounded_receive, bounded_send)
        except MultiPartException:
            if not exceeded:
                raise
        if exceeded:
            # Request.form may translate the parser exception to 400; always
            # expose the byte-budget failure as 413 after parser cleanup.
            await response(scope, receive, send)
