from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from Application.browser_core.live_session_capture import borrow_live_portal_page
from Application.browser_core.session import GST_SAFE_URL
from Application.security.authentication.routes import current_user
from Application.sidecar.client_access import authorize_session
from Application.sidecar.security import require_scope
from Application.sidecar.session_store import get_active_session, get_session


router = APIRouter(
    prefix="/portal-pw-session",
    tags=["portal-pw-session"],
    dependencies=[Depends(require_scope("ui:ordinary"))],
)


class CaptureRequest(BaseModel):
    session_id: str = ""


@router.post("/capture")
async def capture(req: CaptureRequest, user=Depends(current_user)) -> dict[str, object]:
    """Prove a memory-only handoff by opening and closing a same-context page."""
    session_id = str(req.session_id or "").strip()
    if not session_id:
        active = get_active_session()
        session_id = active[0] if active else ""
    session = get_session(session_id) if session_id else None
    if session is None:
        raise HTTPException(status_code=404, detail="No active GST portal session was found.")
    await authorize_session(user, session_id)
    if not session.is_browser_running():
        raise HTTPException(status_code=409, detail="The GST portal browser is closed.")

    async with borrow_live_portal_page(session) as page:
        await page.goto(GST_SAFE_URL, wait_until="domcontentloaded", timeout=30000)
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        browser_choice = str(getattr(session, "browser_choice", "pw") or "pw").strip().lower()
        return {
            "captured": True,
            "authenticated": True,
            "browser_choice": browser_choice,
            "storage": "memory_only",
            "temporary_page_closed": True,
        }
