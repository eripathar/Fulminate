"""Private utility contracts with no filesystem or browser-control input."""
from typing import Literal
from pathlib import Path
import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from Application.sidecar.remote_services import remote_services
from Application.sidecar.remote_pdf import pdf_defaults, execute_pdf
from Application.sidecar.remote_search import review_search, start_search, search_status

router = APIRouter()


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PasswordRequest(StrictRequest):
    password: str


class SearchReviewRequest(StrictRequest):
    client_id: str | None = None
    manual_text: str = ""
    upload_id: str = ""


class SearchRequest(StrictRequest):
    client_id: str | None = None
    portal_id: str = ""
    gstins: list[str] = Field(default_factory=list)
    mode: Literal["without_login", "with_login"] = "without_login"
    headless: bool = True
    save_screenshots: bool = False
    check_filing_status: bool = True
    filing_fy_limit: int | None = 0


def unavailable() -> HTTPException:
    return HTTPException(409, "The utility operation could not finish. Reconcile its status or review the runtime machine.")


@router.get("/utilities/pdf-password/defaults")
async def defaults():
    return pdf_defaults()


@router.post("/uploads/{upload_id}/pdf-password/execute")
async def pdf_execute(upload_id: str, payload: PasswordRequest, request: Request):
    services = remote_services(request)
    try:
        return await execute_pdf(services, services.context(request), upload_id, payload.password,
                                 services.workspace.settings_file.parent)
    except (ValueError, KeyError, RuntimeError, OSError):
        raise unavailable() from None


@router.post("/utilities/search-tp/review")
async def search_review(payload: SearchReviewRequest, request: Request):
    services = remote_services(request)
    try:
        return await services.run_file_operation(review_search, services, services.context(request, payload.client_id),
                                       payload.manual_text, payload.upload_id)
    except (ValueError, KeyError, RuntimeError, OSError, HTTPException):
        raise unavailable() from None


@router.post("/utilities/search-tp/start")
async def search_start(payload: SearchRequest, request: Request):
    services = remote_services(request)
    try:
        return await start_search(request, services,
            services.context(request, payload.client_id, operation_group="portal"), payload.model_dump())
    except (ValueError, KeyError, RuntimeError, OSError, HTTPException):
        raise unavailable() from None


@router.get("/utilities/search-tp/job/{job_id}")
async def search_get(job_id: str, request: Request, client_id: str | None = None):
    services = remote_services(request)
    try:
        return search_status(services.context(request, client_id, operation_group="portal"), services, job_id)
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None


@router.post("/utilities/search-tp/job/{job_id}/cancel")
async def search_cancel(job_id: str, request: Request, client_id: str | None = None):
    services = remote_services(request)
    try:
        return search_status(services.context(request, client_id, operation_group="portal"), services, job_id, cancel=True)
    except (ValueError, KeyError, RuntimeError):
        raise unavailable() from None
