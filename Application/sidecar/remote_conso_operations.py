"""Consolidation uses the shared desktop operation with native opening disabled."""
from __future__ import annotations

import mimetypes
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from Application.sidecar.models import ConsoJobStartRequest
from Application.sidecar.remote_processing_inputs import resolve_input
from Application.sidecar.remote_reco_operations import processing_state


class RemoteConsoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    periods: list[str]
    return_type: str
    validate_flag: bool = Field(default=False, alias="validate")
    gstr1_input_ids: list[str] = Field(default_factory=list)
    gstr1_pdf_input_ids: list[str] = Field(default_factory=list)
    gstr2b_input_ids: list[str] = Field(default_factory=list)
    gstr3b_input_ids: list[str] = Field(default_factory=list)


class RemoteConsoAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    action: str
    portal_id: str = ""


def job_store():
    # One store keeps existing desktop Activity/status integration authoritative.
    from Application.sidecar.conso_jobs import _CONSO_JOBS
    return _CONSO_JOBS


from Application.sidecar.conso_public_result import (
    public_conso_result as project_result, public_conso_status as project_status,
)


def owned_job(services, context, job_id: str) -> dict:
    if not context.owns(processing_state(services).jobs.get(job_id)):
        raise KeyError("The selected consolidation job is unavailable.")
    return job_store()[job_id]


def _resolve_paths(services, context, payload: RemoteConsoRequest) -> dict:
    paths = {}
    for name in ("gstr1", "gstr1_pdf", "gstr2b", "gstr3b"):
        extensions = {"gstr1": {".json", ".zip"}, "gstr1_pdf": {".pdf"},
                      "gstr2b": {".json"}, "gstr3b": {".pdf", ".json"}}[name]
        paths[f"{name}_paths"] = [str(resolve_input(services, context, identifier, "conso",
                                                       extensions=frozenset(extensions), return_source=True))
                                  for identifier in getattr(payload, f"{name}_input_ids")]
    return paths


async def start(services, context, root: Path, folder: str, payload: RemoteConsoRequest,
                modules: dict[str, bool]) -> dict:
    paths = await services.run_file_operation(_resolve_paths, services, context, payload)
    req = ConsoJobStartRequest(base_dir=str(root), gstin_folder=folder, periods=payload.periods,
                               return_type=payload.return_type, validate=payload.validate_flag, **paths)
    from Application.sidecar.conso_jobs import start_conso_job
    def record_owner(job_id):
        job_store()[job_id].update(owner=context.principal_id.removeprefix("user:"), remote_job=True)
        processing_state(services).jobs[job_id] = context.binding

    def publish(job_id, result):
        outputs = []
        if result.get("output_path"):
            path = Path(result["output_path"])
            outputs.append(services.outputs.publish(context, job_id, root, path,
                media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream").descriptor())
        job_store()[job_id]["remote_outputs"] = outputs
    response = await start_conso_job(req, installed_modules=modules, open_outputs=False, on_output=publish,
                                     on_started=record_owner)
    return project_status(response.job_id, job_store()[response.job_id])


async def submit_action(services, context, job_id: str, action: str, session_id: str = "") -> dict:
    job = owned_job(services, context, job_id)
    from Application.sidecar.conso_jobs import submit_missing_action
    from Application.sidecar.models import ConsoMissingActionRequest
    await submit_missing_action(job_id, ConsoMissingActionRequest(action=action, session_id=session_id),
                                download_available=bool(job.get("installed_modules", {}).get("download-pw")))
    return project_status(job_id, job)
