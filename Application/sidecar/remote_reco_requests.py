"""Resolve private resources before calling the shared reconciliation builder."""
from __future__ import annotations

from pathlib import Path

from pydantic import ConfigDict, Field

from Application.business_records.reco_operation_records import RecoOperationOptions, RecoOperationRequest
from Application.business_workflows.reco_request_workflow import build_reco_request
from Application.sidecar.remote_processing_inputs import ANNUAL_8A_EXTENSIONS, BOOK_EXTENSIONS, resolve_input
from Application.sidecar.remote_permissions import TransferError

SOURCE_ROLES = ("gstr1", "gstr1_pdf", "gstr2b", "gstr3b", "ewb", "einv")



class RemoteRecoRequest(RecoOperationOptions):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    purchase_input_id: str | None = None
    annual_8a_input_ids: list[str] = Field(default_factory=list)
    anchor_input_id: str | None = None
    satellite_1_input_id: str | None = None
    gstr1_input_ids: list[str] = Field(default_factory=list)
    gstr1_pdf_input_ids: list[str] = Field(default_factory=list)
    gstr2b_input_ids: list[str] = Field(default_factory=list)
    gstr3b_input_ids: list[str] = Field(default_factory=list)
    ewb_input_ids: list[str] = Field(default_factory=list)
    einv_input_ids: list[str] = Field(default_factory=list)



def canonical_request(payload, services, context, root: Path, folder: str,
                      settings: dict, tally_references: set[str]):
    values = payload.model_dump(exclude={"client_id", "purchase_input_id", "annual_8a_input_ids", "anchor_input_id",
                                         "satellite_1_input_id", *(f"{role}_input_ids" for role in SOURCE_ROLES)})
    values.update(base_dir=str(root), gstin_folder=folder)
    if payload.annual_8a_input_ids and payload.reco_kind != "gstr8a_vs_2b":
        raise ValueError("Annual 8A inputs are only valid for 8A reconciliation.")
    values["annual_8a_paths"] = [str(resolve_input(services, context, identifier, payload.reco_kind, extensions=ANNUAL_8A_EXTENSIONS)) for identifier in payload.annual_8a_input_ids]
    for role in ("purchase", "anchor", "satellite_1"):
        identifier = getattr(payload, f"{role}_input_id")
        name = "annual_8a_xlsx" if role == "purchase" and payload.reco_kind == "gstr8a_vs_2b" else "purchase_register_xlsx" if role == "purchase" else f"{role}_path"
        path = None
        if identifier:
            try:
                extensions = ANNUAL_8A_EXTENSIONS if payload.reco_kind == "gstr8a_vs_2b" else BOOK_EXTENSIONS
                path = resolve_input(services, context, identifier, payload.reco_kind, extensions=extensions)
            except TransferError:
                # Outward's Books panel uses the same sales-register input and
                # template as Sales vs GSTR1. Reuse only that owned resource role.
                if role != "purchase" or payload.reco_kind != "outward_vs_ewb_einv":
                    raise
                path = resolve_input(services, context, identifier, "sales_vs_gstr1", extensions=BOOK_EXTENSIONS)
        values[name] = str(path) if path else None
    extensions = {"gstr1": {".zip", ".json"}, "gstr1_pdf": {".pdf"}, "gstr2b": {".json"},
                  "gstr3b": {".pdf", ".json"}, "ewb": {".xlsx", ".xls", ".csv", ".zip"},
                  "einv": {".xlsx", ".xls"}}
    for role in SOURCE_ROLES:
        values[f"{role}_paths"] = [str(resolve_input(services, context, identifier, payload.reco_kind,
                                                     extensions=frozenset(extensions[role]), return_source=True))
                                    for identifier in getattr(payload, f"{role}_input_ids")]
    if payload.purchase_import_ref and payload.purchase_import_ref not in tally_references:
        raise ValueError("The Tally import is unavailable for this customer.")
    from Application.sidecar.tally_import_store import tally_import_store
    return build_reco_request(RecoOperationRequest.model_validate(values), download_dir=root,
                              settings=settings, tally_row_count=tally_import_store.row_count)
