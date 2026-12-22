"""One canonical launch builder for all reconciliation transports."""
from pathlib import Path
from typing import Any, Callable

from Application.business_records.reco_operation_records import RecoOperationRequest
from Application.business_workflows.settings_workflow import as_bool_setting
from Application.processing.core import RecoRequest
from Application.processing.reco.common.two_way_reco_defaults import RECO_EXCEL_OPTIONS
from Application.processing.reco.common.two_way_reco_settings_profile import (
    SUPPORTED_TWO_WAY_RECO_KINDS,
    normalize_party_name_source,
)
from Application.processing.reco.common.two_way_reco_settings_store import get_two_way_reco_setup_payload
from Application.processing.source_files.file_access import report_source_lock

def build_reco_request(req: RecoOperationRequest, *, download_dir: Path,
                       settings: dict[str, Any], tally_row_count: Callable[[str], int]) -> RecoRequest:
    payload = req.model_dump()
    payload.pop("purchase_data_start_row")
    payload["input_origin"] = (
        "tally" if req.purchase_import_ref else
        "file-mapped" if req.purchase_register_xlsx and req.purchase_column_mapping else
        "file" if req.purchase_register_xlsx else
        "inline"
    )
    if req.purchase_import_ref:
        if req.purchase_rows:
            raise ValueError("Use either a Tally import reference or inline purchase rows, not both.")
        tally_row_count(req.purchase_import_ref)
    payload["base_dir"] = download_dir
    if req.purchase_register_xlsx:
        purchase_path = Path(str(req.purchase_register_xlsx)).resolve()
        payload["purchase_register_xlsx"] = purchase_path
    if req.annual_8a_xlsx:
        payload["annual_8a_xlsx"] = Path(str(req.annual_8a_xlsx)).resolve()
    payload["annual_8a_paths"] = [Path(item).resolve() for item in req.annual_8a_paths]
    if req.purchase_column_mapping:
        if req.reco_kind != "purchase_vs_2b" or req.purchase_import_ref or req.purchase_rows or not req.purchase_register_xlsx:
            raise ValueError("Column mapping is only available for a file-backed Purchase vs 2B import.")
        with report_source_lock(purchase_path):
            from Application.processing.reco.purchase_2b.register_mapping import load_mapped_purchase_dataframe

            mapped = load_mapped_purchase_dataframe(
                Path(str(req.purchase_register_xlsx)),
                header_row=int(req.purchase_header_row or 0),
                column_mapping=dict(req.purchase_column_mapping),
                sheet_name=req.purchase_sheet_name,
                data_start_row=req.purchase_data_start_row,
            )
        if mapped.empty:
            raise ValueError(
                "Purchase template is empty. Add at least one purchase row, save it, and close the file before running reconciliation."
            )
        payload["purchase_rows"] = mapped.to_dict("records")
        payload["purchase_source_path"] = purchase_path
        payload["purchase_register_xlsx"] = None
    payload["gstr1_paths"] = [Path(item).resolve() for item in req.gstr1_paths]
    payload["gstr1_pdf_paths"] = [Path(item).resolve() for item in req.gstr1_pdf_paths]
    payload["gstr2b_paths"] = [Path(item).resolve() for item in req.gstr2b_paths]
    payload["gstr3b_paths"] = [Path(item).resolve() for item in req.gstr3b_paths]
    payload["ewb_paths"] = [Path(item).resolve() for item in req.ewb_paths]
    payload["einv_paths"] = [Path(item).resolve() for item in req.einv_paths]
    if req.anchor_path:
        anchor_path = Path(str(req.anchor_path)).resolve()
        payload["anchor_path"] = anchor_path
    if req.satellite_1_path:
        satellite_path = Path(str(req.satellite_1_path)).resolve()
        payload["satellite_1_path"] = satellite_path
    extra_sheets = as_bool_setting(settings, "purchase_reco_extra_sheets", False)
    algo_config = dict(payload.get("algo_config") or {})
    if req.reco_kind in SUPPORTED_TWO_WAY_RECO_KINDS:
        saved_settings = get_two_way_reco_setup_payload(settings, req.reco_kind)["effective_settings"]
        for key in RECO_EXCEL_OPTIONS:
            algo_config.setdefault(key, saved_settings[key])
        party_name_source = algo_config.get("export_party_name_source", req.party_name_source)
        if party_name_source in (None, "", "auto"):
            party_name_source = saved_settings["export_party_name_source"]
        payload["party_name_source"] = normalize_party_name_source(party_name_source)
    algo_config["include_extra_sheets"] = extra_sheets
    for key in ("exclude_rcm", "exclude_ineligible"):
        setting = f"purchase_reco_{key}"
        uses_run_setting = req.reco_kind == "gstr8a_vs_2b" or (
            req.reco_kind == "purchase_vs_2b" and setting in algo_config
        )
        algo_config[key] = as_bool_setting(algo_config if uses_run_setting else settings, setting, False)
    payload["algo_config"] = algo_config
    return RecoRequest.model_validate(payload)
