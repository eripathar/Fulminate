from __future__ import annotations

import asyncio
from datetime import date, timedelta
from hashlib import sha256
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from Application.notices.notice_repository import (
    NoticeNotFoundError,
    NoticeQuery,
    NoticeRepositoryError,
    NoticeRevisionError,
    NoticeSelection,
    upcoming_india_day,
)
from Application.notices.pagination import paginate_stored_records
from Application.sidecar.notice_paths import (
    create_client_notice_repository,
    reject_request_controlled_notice_root,
    upcoming_notice_paths,
)
from Application.sidecar.security import require_scope
from Application.sidecar.routes.app_update import is_upcoming_host, require_upcoming_enabled
from Application.security.authentication.routes import current_user, request_user
from Application.security.authentication.service import UserIdentity
from Application.security.authorization.service import effective_client_ids, require_client_access
from Application.tool_runtime.client_directory import ClientDirectory, ClientResolutionError, DirectoryClient

router = APIRouter(
    prefix="/api/notices", tags=["notices"],
    dependencies=[Depends(require_scope("ui:ordinary")), Depends(reject_request_controlled_notice_root)],
)
_STORE = create_client_notice_repository()
UPCOMING_HORIZON_DAYS = 45


class SelectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notice_keys: list[str] = Field(default_factory=list, max_length=1000)
    filter: str = ""

    @model_validator(mode="after")
    def exactly_one(self) -> "SelectionModel":
        if bool(self.notice_keys) == bool(self.filter):
            raise ValueError("Choose notice_keys or a filter, but not both.")
        return self

    def domain(self) -> NoticeSelection:
        return NoticeSelection(tuple(self.notice_keys), self.filter)


class FieldsRequest(BaseModel):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    expected_edit_revision: int = Field(ge=0)
    edited_by: str = Field(default="User", max_length=120)
    updates: dict[str, Any]
    upcoming_binding: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ViewStatusRequest(SelectionModel):
    client_id: str = Field(pattern=r"^cl_[0-9a-f]{32}$")
    seen: bool


async def _require_client(client_id: str) -> DirectoryClient:
    try:
        return await ClientDirectory().by_id(client_id)
    except ClientResolutionError as exc:
        raise HTTPException(status_code=404, detail="Saved client was not found.") from exc


async def _call(client_id: str, operation, *args, **kwargs):
    await _require_client(client_id)
    try:
        return await asyncio.to_thread(operation, client_id, *args, **kwargs)
    except NoticeRevisionError as exc:
        raise HTTPException(status_code=409, detail={"code": "notice_revision_conflict", "message": str(exc), "current": exc.current}) from exc
    except NoticeNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (NoticeRepositoryError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _with_revisions(client_id: str, result: dict[str, Any]) -> dict[str, Any]:
    page = await asyncio.to_thread(_STORE.list_notices, client_id, NoticeQuery())
    return {**result, "aggregate_counts": page["aggregate_counts"], "store_revision": page["store_revision"], "discovery_revision": page["discovery_revision"]}


@router.get("")
async def list_notices(
    client_id: str, cursor: str = "", filter: str = "all", sort: str = "portal_order",
    direction: Literal["asc", "desc"] = "desc",
    user=Depends(current_user),
) -> dict[str, Any]:
    from Application.business_workflows.list_saved_notices import list_saved_notices
    try:
        await _require_client(client_id)
        require_client_access(user, client_id)
        _, page = await list_saved_notices(clients=ClientDirectory(), repository=_STORE,
            client_id=client_id, query=NoticeQuery(filter, sort, direction), cursor=cursor)
        return page
    except ClientResolutionError as exc:
        raise HTTPException(status_code=404, detail="Saved client was not found.") from exc
    except NoticeNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NoticeRevisionError as exc:
        raise HTTPException(status_code=409, detail={"code": "notice_revision_conflict", "message": str(exc), "current": exc.current}) from exc
    except (NoticeRepositoryError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{notice_key}/history")
async def get_history(notice_key: str, client_id: str, cursor: str = "", user=Depends(current_user)) -> dict[str, Any]:
    await _require_client(client_id)
    require_client_access(user, client_id)
    return await _call(client_id, _STORE.get_history, notice_key, cursor)


def _upcoming_records(
    clients: tuple[DirectoryClient, ...], notice_key: str | None = None, *, today: date, horizon: str | None = None,
    for_edit: bool = False,
):
    try:
        paths = upcoming_notice_paths(clients)
    except (OSError, ValueError):
        paths = {}
    records = {}
    for client in clients:
        path = paths.get(client.client_id)
        if path is None:
            continue
        try:
            records[client.client_id] = _STORE.read_current(
                client.client_id, client.gstin.strip().upper(), path, notice_key, today=today, horizon=horizon,
                for_edit=for_edit,
            )
        except (OSError, UnicodeError, NoticeRepositoryError):
            records[client.client_id] = None
    return records


def _same_gst_login(original: DirectoryClient, current: DirectoryClient) -> bool:
    return current.gst_login_id == original.gst_login_id and current.gstin == original.gstin


def _edit_binding(client: DirectoryClient) -> str:
    return sha256(f"{client.client_id}:{client.gst_login_id}:{client.gstin}".encode()).hexdigest()


# Session and grant lookups query the credentials database, so they run off the event loop.
def _live_client_ids(request: Request) -> frozenset[str]:
    return effective_client_ids(request_user(request))


def _recheck_client_access(request: Request, client_id: str) -> None:
    require_client_access(request_user(request), client_id)


@router.get("/upcoming", dependencies=[Depends(require_upcoming_enabled)])
async def upcoming_notices(request: Request, response: Response, _user=Depends(current_user)) -> dict[str, Any]:
    directory = ClientDirectory()
    saved = await directory.all()
    allowed = await asyncio.to_thread(_live_client_ids, request)
    clients = tuple(client for client in saved if client.client_id in allowed and client.gst_login_id)
    today = upcoming_india_day()
    horizon = (today + timedelta(days=UPCOMING_HORIZON_DAYS)).isoformat()
    records = await asyncio.to_thread(_upcoming_records, clients, today=today, horizon=horizon)
    current = {client.client_id: client for client in await directory.all()}
    allowed_now = await asyncio.to_thread(_live_client_ids, request)
    events = []
    client_status = []
    host = is_upcoming_host(request)
    for client in clients:
        client_id = client.client_id
        if client_id not in allowed_now or client_id not in records or client_id not in current:
            continue
        if not _same_gst_login(client, current[client_id]):
            continue
        snapshot = records[client_id]
        notices = snapshot[1] if snapshot is not None else ()
        unread_count = None if snapshot is None else sum(item["view_status"] in {"new", "updated"} for item in notices)
        client_status.append({"client_id": client_id, "unread_count": unread_count})
        for notice in notices:
            reminders = []
            if notice["response_reminder_on"] and notice["response_reminder_on"] <= horizon:
                reminders.append(("notice_due", notice["response_reminder_on"], "Notice response due"))
            if notice["follow_up_on"] and notice["follow_up_on"] <= horizon:
                reminders.append(("notice_followup", notice["follow_up_on"], "Notice follow-up"))
            if notice["view_status"] in {"new", "updated"}:
                title = "Updated GST notice" if notice["view_status"] == "updated" else "New GST notice"
                reminders.append(("notice_unread", None, title))
            for kind, due_on, title in reminders:
                events.append({
                    "kind": kind, "date": due_on, "title": title,
                    "client_id": client_id, "client_name": current[client_id].name,
                    "notice_key": notice["notice_key"],
                    "notice_type": notice.get("notice_type"), "due_on": notice.get("due_on"),
                    "status": notice.get("status"), "assigned_to": notice.get("assigned_to"),
                    "follow_up": notice.get("follow_up"), "editable": host and bool(notice.get("editable")),
                    "id": f'{kind}:{client_id}:{notice["notice_key"]}',
                })
    response.headers["Cache-Control"] = "no-store"
    return {"client_status": client_status, "events": events}


async def _read_client_upcoming(
    request: Request, user: UserIdentity, client_id: str, notice_key: str | None = None,
    *, for_edit: bool = False,
) -> tuple[int, list[dict[str, Any]]]:
    await asyncio.to_thread(require_client_access, user, client_id)
    client = await _require_client(client_id)
    await asyncio.to_thread(_recheck_client_access, request, client_id)
    records = await asyncio.to_thread(_upcoming_records, (client,), notice_key, today=upcoming_india_day(), for_edit=for_edit)
    try:
        current = await ClientDirectory().by_id(client_id)
    except ClientResolutionError:
        current = None
    await asyncio.to_thread(_recheck_client_access, request, client_id)
    snapshot = records.get(client_id)
    if snapshot is None or current is None or not _same_gst_login(client, current):
        raise HTTPException(status_code=404, detail="Saved notices are unavailable.")
    if for_edit and snapshot[1]:
        snapshot[1][0]["upcoming_binding"] = _edit_binding(current)
    return snapshot


@router.get("/upcoming/saved", dependencies=[Depends(require_upcoming_enabled)])
async def upcoming_saved_notice(
    request: Request, response: Response,
    client_id: str = Query(pattern=r"^cl_[0-9a-f]{32}$"),
    notice_key: str = Query(pattern=r"^[0-9a-f]{64}$"),
    user=Depends(current_user),
) -> dict[str, Any]:
    _, notices = await _read_client_upcoming(request, user, client_id, notice_key)
    if not notices:
        raise HTTPException(status_code=404, detail="Saved notice is unavailable.")
    response.headers["Cache-Control"] = "no-store"
    return notices[0]


@router.get("/upcoming/edit", dependencies=[Depends(require_upcoming_enabled)])
async def upcoming_notice_for_edit(
    request: Request, response: Response,
    client_id: str = Query(pattern=r"^cl_[0-9a-f]{32}$"),
    notice_key: str = Query(pattern=r"^[0-9a-f]{64}$"),
    user=Depends(current_user),
) -> dict[str, Any]:
    if not is_upcoming_host(request):
        raise HTTPException(403, "Notice editing from Upcoming is available on the host PC.")
    _, notices = await _read_client_upcoming(request, user, client_id, notice_key, for_edit=True)
    if not notices:
        raise HTTPException(404, "The saved notice is unavailable for editing.")
    response.headers["Cache-Control"] = "no-store"
    return notices[0]


@router.get("/upcoming/client", dependencies=[Depends(require_upcoming_enabled)])
async def upcoming_client_notices(
    request: Request, response: Response,
    client_id: str = Query(pattern=r"^cl_[0-9a-f]{32}$"),
    notice_key: str | None = Query(default=None, pattern=r"^[0-9a-f]{64}$"),
    cursor: str = Query(default="", max_length=1024),
    user=Depends(current_user),
) -> dict[str, Any]:
    revision, notices = await _read_client_upcoming(request, user, client_id)
    selected = next((notice for notice in notices if notice["notice_key"] == notice_key), None)
    try:
        page, next_cursor = paginate_stored_records(
            notices, cursor=cursor, client_id=client_id, record_type="upcoming notices",
            revision=revision, query=(notice_key or "",),
            invalid_cursor_message="The saved notices page is invalid.",
            revision_error=lambda: HTTPException(409, "Saved notices changed. Return to the first page."),
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "The saved notices page is invalid.") from exc
    response.headers["Cache-Control"] = "no-store"
    return {"notices": page, "selected": selected, "next_cursor": next_cursor}


@router.patch("/{notice_key}/effective-fields")
async def patch_fields(request: Request, notice_key: str, payload: FieldsRequest, user=Depends(current_user)) -> dict[str, Any]:
    require_client_access(user, payload.client_id)
    client = await _require_client(payload.client_id)
    mutation = None
    if payload.upcoming_binding is not None:
        require_upcoming_enabled(request)
        if not is_upcoming_host(request):
            raise HTTPException(403, "Notice editing from Upcoming is available on the host PC.")
        if _edit_binding(client) != payload.upcoming_binding:
            raise HTTPException(409, "This notice changed after it was opened.")
        destination = await asyncio.to_thread(upcoming_notice_paths, (client,))
        path = destination.get(client.client_id)
        if path is None:
            raise HTTPException(404, "The saved notice is unavailable for editing.")

        def verify_edit_access() -> None:
            try:
                current = ClientDirectory().by_id_sync(client.client_id)
            except ClientResolutionError as exc:
                raise HTTPException(404, "The saved notice is unavailable for editing.") from exc
            if not _same_gst_login(client, current):
                raise HTTPException(409, "This notice changed after it was opened.")
            _recheck_client_access(request, client.client_id)

        def bound_mutation(client_id: str):
            return _STORE.edit_canonical(client_id, client.gstin.strip().upper(), path, verify_edit_access)

        mutation = bound_mutation

    def save(client_id: str):
        _recheck_client_access(request, client_id)
        return _STORE.update_fields(
            client_id, notice_key, payload.expected_edit_revision, edited_by=payload.edited_by,
            updates=payload.updates, mutation=mutation,
        )

    notice = await _call(payload.client_id, save)
    return await _with_revisions(payload.client_id, {"notice": notice})


@router.patch("/view-status")
async def set_view_status(payload: ViewStatusRequest, user=Depends(current_user)) -> dict[str, Any]:
    await _require_client(payload.client_id)
    require_client_access(user, payload.client_id)
    result = await _call(payload.client_id, _STORE.set_view_status, payload.domain(), payload.seen)
    return await _with_revisions(payload.client_id, result)
