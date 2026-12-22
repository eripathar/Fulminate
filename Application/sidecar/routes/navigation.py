from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from Application.browser_core.navigateto import NavigationHelper
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_session
from Application.sidecar.models import NavigateRequest
from Application.sidecar.session_store import get_session

router = APIRouter(tags=["navigation"])
NOTICE_MODULE_PAGE_IDS = frozenset({"notice_dashboard", "notices_intimations"})


@router.post("/navigate")
async def navigate(req: NavigateRequest, request: Request, user=Depends(current_user)):
    await authorize_session(user, req.session_id)
    registry = request.app.state.module_registry
    if req.page_id in NOTICE_MODULE_PAGE_IDS:
        record = registry.get_record("notices-basic")
        if record is None or not record.available:
            raise HTTPException(
                status_code=409,
                detail=record.message if record and record.message else "Notices Basic module is unavailable.",
            )
    downloader = get_session(req.session_id)
    if not downloader:
        raise HTTPException(status_code=404, detail="Session not found")
    if not downloader.is_browser_running():
        raise HTTPException(status_code=409, detail="Portal browser is closed. Click GST Portal to reopen.")

    nav = NavigationHelper(downloader)
    success, message = await nav.navigate_with_auto_login(req.page_id)
    return {"success": success, "message": message, "page_id": req.page_id}
