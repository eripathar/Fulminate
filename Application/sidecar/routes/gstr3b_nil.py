from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from Application.business_rules.period_rules import normalize_browser_period_token
from Application.sidecar.security import require_scope
from Application.sidecar.routes.session_adoption import require_session_access
from Application.sidecar.session_store import get_session


router = APIRouter(prefix="/gstr3b-nil", tags=["gstr3b-nil"], dependencies=[Depends(require_scope("ui:ordinary")), Depends(require_session_access)])


class Gstr3bNilProbeRequest(BaseModel):
    session_id: str
    financial_year: str = ""
    quarter: str = ""
    period: str = ""
    period_token: str = ""


class Gstr3bNilPrepareRequest(Gstr3bNilProbeRequest):
    confirm_declaration: bool = False
    resume_prepared_nil: bool = False


def _resolve_period(req: Gstr3bNilProbeRequest) -> tuple[str, str, str]:
    if req.period_token:
        browser_period = normalize_browser_period_token(req.period_token)
        if not browser_period:
            raise HTTPException(status_code=422, detail="Select one valid GST return period.")
        financial_year, quarter, period = browser_period.split("_", 2)
        return financial_year, quarter, period
    if req.financial_year and req.quarter and req.period:
        return req.financial_year, req.quarter, req.period
    raise HTTPException(status_code=422, detail="Select one GST return period.")


def _session(session_id: str):
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.is_browser_running():
        raise HTTPException(status_code=409, detail="Portal browser is closed. Log in again before preparing GSTR-3B.")
    return session


@router.post("/probe")
async def probe(req: Gstr3bNilProbeRequest) -> dict[str, str]:
    from Application.returns.gstr3b_nil_probe import probe_gstr3b_nil_return

    financial_year, quarter, period = _resolve_period(req)
    result = await probe_gstr3b_nil_return(_session(req.session_id), financial_year=financial_year, quarter=quarter, period=period)
    return asdict(result)


@router.post("/prepare")
async def prepare(req: Gstr3bNilPrepareRequest) -> dict[str, object]:
    from Application.returns.gstr3b_nil_probe import prepare_gstr3b_nil_return

    financial_year, quarter, period = _resolve_period(req)
    result = await prepare_gstr3b_nil_return(
        _session(req.session_id), financial_year=financial_year, quarter=quarter, period=period,
        confirm_declaration=req.confirm_declaration, resume_prepared_nil=req.resume_prepared_nil,
    )
    return result.as_public_dict()
