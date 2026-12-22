"""Authorize native annual 8A inputs before any file is inspected."""
from pathlib import Path

from fastapi import Depends, HTTPException

from Application.business_records.reco_operation_records import RecoOperationRequest
from Application.path_layout import imports_dir, table8a_dir
from Application.security.authentication.routes import current_user
from Application.sidecar.routes.reco_8a_inputs import _contained, _root, _year


async def authorize_annual_8a(req: RecoOperationRequest, user=Depends(current_user)) -> None:
    if req.reco_kind != "gstr8a_vs_2b":
        if req.annual_8a_xlsx or req.annual_8a_paths:
            raise HTTPException(422, "Table 8A inputs are only available for Table 8A reconciliation.")
        return
    root = await _root(user, req.base_dir, req.gstin_folder)
    client = root / req.gstin_folder
    if req.annual_8a_xlsx and req.annual_8a_paths:
        raise HTTPException(422, "Select Table 8A files using one input method.")
    if req.annual_8a_xlsx:
        _contained(Path(req.annual_8a_xlsx), client, client)
    if not req.annual_8a_paths:
        return
    if not req.fy:
        raise HTTPException(422, "Select a financial year for the Table 8A files.")
    saved = table8a_dir(root, req.gstin_folder, _year(req.fy))
    temporary = imports_dir(root, req.gstin_folder) / ".table8a-temporary"
    for raw in req.annual_8a_paths:
        path = Path(raw)
        for parent in (saved, temporary):
            try:
                _contained(path, parent, client)
                break
            except HTTPException:
                continue
        else:
            raise HTTPException(403, "A Table 8A input is outside the selected client's permitted folders.")
