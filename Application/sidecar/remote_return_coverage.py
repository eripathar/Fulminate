"""Customer-owned return coverage using the existing canonical source loaders."""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

router = APIRouter()


class CoverageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    periods: list[str]
    return_type: str
    allow_gstr1_json: bool = True
    require_sysgen_pdf: bool = False


def source_coverage(root: Path, folder: str, periods: list[str], return_type: str,
                    allow_gstr1_json: bool, require_sysgen_pdf: bool) -> dict:
    requested = [str(period).strip() for period in periods if str(period).strip()]
    from Application.downloads.index.file_locations import availability_db_path
    from Application.downloads.index.find_files import get_client_index_state
    index_state = get_client_index_state(availability_db_path(root, folder), root, folder)
    normalized = return_type.strip().upper()
    if normalized == "GSTR3B" and require_sysgen_pdf:
        from Application.processing.conso.sysgen_preflight import preflight_sysgen

        records = preflight_sysgen(root, folder, requested)
        verified = [period for period in requested if period in records
                    and (facts := records[period].sysgen) is not None and facts.has_4a5_net]
        unverified = [period for period in requested if period in records and period not in verified
                      and records[period].preparation_status != "identity_mismatch"]
        return {"available_periods": verified, "unverified_periods": unverified,
                "missing_periods": [period for period in requested if period not in verified and period not in unverified],
                "available": len(verified), "total": len(requested), "index_state": index_state}

    selections: list[tuple[str, str]]
    if normalized == "GSTR2B":
        selections = [("GSTR2B", "json")]
    elif normalized in {"GSTR1_PDF", "GSTR3B"}:
        scan_type = "GSTR1" if normalized == "GSTR1_PDF" else "GSTR3B"
        selections = [(scan_type, "pdf")]
        if normalized == "GSTR3B":
            selections.append((scan_type, "json"))
    elif normalized == "GSTR1":
        selections = [("GSTR1", "json" if allow_gstr1_json else "zip")]
    else:
        raise ValueError("Unsupported reconciliation return source.")
    from Application.processing.source_files.select_files import find_indexed_coverage, select_files
    available: set[str] = set()
    for kind, file_format in selections:
        available.update(find_indexed_coverage(root, folder, requested, kind, file_format))
    missing = [period for period in requested if period not in available]
    if missing:
        for kind, file_format in selections:
            available.update(select_files(root, folder, missing, kind, file_format).files)
    found = [period for period in requested if period in available]
    missing = [period for period in requested if period not in available]
    return {"available_periods": found, "missing_periods": missing,
            "available": len(found), "total": len(requested), "index_state": index_state}


@router.post("/return-import/coverage")
async def coverage(payload: CoverageRequest, request: Request) -> dict:
    from Application.sidecar.routes.remote import selected_customer
    root, folder = selected_customer(request, payload.client_id)
    try:
        return await asyncio.to_thread(source_coverage, root, folder, payload.periods,
                                       payload.return_type, payload.allow_gstr1_json, payload.require_sysgen_pdf)
    except (ValueError, OSError):
        raise HTTPException(422, "Return coverage could not be checked. Review the selected customer and periods.") from None
