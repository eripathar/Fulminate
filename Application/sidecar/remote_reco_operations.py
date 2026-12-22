"""Private adapters call the existing reconciliation coordinator and workflows."""
from __future__ import annotations

import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from Application.business_workflows.settings_workflow import load_settings
from Application.sidecar.reco_coordination import reco_job_manager
from Application.sidecar.remote_processing_inputs import retain_saved_source
from Application.sidecar.remote_reco_projection import project_job
from Application.business_records.public_projection import public_business_value
from Application.sidecar.remote_reco_requests import canonical_request


@dataclass
class ProcessingState:
    """Transport ownership and output handles; business jobs live in shared services."""
    jobs: dict[str, tuple] = field(default_factory=dict)
    tally: dict[tuple, set[str]] = field(default_factory=dict)
    outputs: dict[str, list[dict]] = field(default_factory=dict)

    async def aclose(self) -> None:
        self.jobs.clear()
        self.tally.clear()
        self.outputs.clear()


def processing_state(services) -> ProcessingState:
    state = getattr(services, "processing_state", None)
    if state is None:
        state = ProcessingState()
        services.processing_state = state
    return state


def processing_binding(services, job_id: str) -> tuple | None:
    state = getattr(services, "processing_state", None)
    return state.jobs.get(job_id) if state is not None else None


def remote_job_identity(job: dict | None, binding: tuple | None) -> dict | None:
    if not binding and not (job and job.get("remote_job")):
        return None
    job = job or {}
    principal = binding[0].removeprefix("user:") if binding and binding[0].startswith("user:") else ""
    owner = str(job.get("owner") or principal)
    client_id = job.get("client_id") or (binding[2] if binding else "")
    if binding and ((principal and owner != principal) or client_id != binding[2]):
        owner = ""
    return {"owner": owner if client_id else "", "client_id": client_id}


def settings_snapshot(app_root: Path):
    return load_settings(app_root / "app_settings.txt", app_root / "app_settings.json")


# Compatibility names delegate to the shared operation, without transport decisions.
from Application.business_workflows.books_reco_workflow import (
    setup_reconciliation as setup, save_reconciliation_settings as save_business_settings,
    create_reconciliation_template,
)


def template(services, context, root: Path, folder: str, kind: str, name: str = "") -> dict:
    created = create_reconciliation_template(root, folder, kind, name)
    entry = services.outputs.publish(context, uuid4().hex, root, created,
                                     media_type=mimetypes.guess_type(created.name)[0] or "application/octet-stream")
    result = retain_saved_source(services, context, root, folder, kind, created)
    return {**result, "outputs": [entry.descriptor()]}


def owned_job(services, context, job_id: str) -> None:
    if not context.owns(processing_state(services).jobs.get(job_id)):
        raise KeyError("The selected reconciliation job is unavailable.")


async def start_job(services, context, root: Path, folder: str, app_root: Path,
                    payload, mode: str, modules: dict[str, bool]) -> dict:
    state = processing_state(services)
    canonical = await services.run_file_operation(canonical_request, payload, services, context, root, folder,
                                         dict(settings_snapshot(app_root).values),
                                         state.tally.get(context.binding, set()))
    review_id = str(canonical.review_state.get("review_session_id") or "")
    if review_id:
        owned_job(services, context, review_id)
    binding = state.jobs[review_id] if review_id else context.binding
    from Application.sidecar.reco_operations import start_reconciliation
    result = await start_reconciliation(canonical, job_mode=mode, installed_modules=modules,
                                        remote_owner=binding[0].removeprefix("user:"))
    state.jobs[result.job_id] = binding
    if result.job_id in reco_job_manager.jobs:
        reco_job_manager.jobs[result.job_id]["reco_kind"] = canonical.reco_kind
    return project_job(result.model_dump(mode="json"), [])


def publish_job_outputs(services, context, root: Path, job_id: str, payload: dict) -> list[dict]:
    state = processing_state(services)
    if job_id in state.outputs:
        return state.outputs[job_id]
    if payload.get("status") != "done":
        return []
    envelope = payload.get("data") or {}
    if envelope.get("status") != "success":
        return []
    data = envelope.get("data") or {}
    paths = []
    if data.get("output_path"):
        paths.append(Path(data["output_path"]))
    for artifact in envelope.get("artifacts") or []:
        if artifact.get("path"):
            paths.append(Path(artifact["path"]))
    # Worker records all declared outputs, including secondary workbooks.
    paths.extend(Path(path) for path in reco_job_manager.jobs[job_id].get("output_paths", []))
    from dataclasses import replace
    owner = replace(context, principal_id=state.jobs[job_id][0], is_admin=False)
    descriptors = []
    for path in dict.fromkeys(paths):
        entry = services.outputs.publish(owner, job_id, root, path,
                                         media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        from Application.sidecar.completed_output_identity import verify_completed_output
        verify_completed_output(reco_job_manager.jobs[job_id], entry)
        descriptors.append(entry.descriptor())
    state.outputs[job_id] = descriptors
    return descriptors


async def job_response(services, context, root: Path, job_id: str, *, stop: bool = False) -> dict:
    owned_job(services, context, job_id)
    from Application.sidecar.reco_operations import reconciliation_status
    response = await reconciliation_status(job_id, stop=stop)
    payload = response.model_dump(mode="json")
    outputs = await services.run_file_operation(publish_job_outputs, services, context, root, job_id, payload)
    return project_job(payload, outputs)


def review_page(services, context, session_id: str, *, phase_id: str = "",
                member_ref: str = "", scope: str, start: int, limit: int) -> dict:
    owned_job(services, context, session_id)
    from Application.sidecar.reco_operations import read_reconciliation_review
    result = read_reconciliation_review(session_id, phase_id=phase_id, member_ref=member_ref,
                                         scope=scope, start=start, limit=limit)
    return public_business_value(result)


def tally_import(services, context, folder: str, b2b: Path, b2b_sheet: str,
                 cdn: Path | None, cdn_sheet: str | None, ignore_rcm: bool) -> dict:
    from Application.business_workflows.tally_import_workflow import import_tally_workbooks
    from Application.sidecar.tally_import_store import tally_import_store
    result = import_tally_workbooks(b2b_path=b2b, b2b_sheet=b2b_sheet, cdn_path=cdn,
                                    cdn_sheet=cdn_sheet, gstin_folder=folder,
                                    ignore_reverse_charge=ignore_rcm,
                                    create_import=tally_import_store.create)
    processing_state(services).tally.setdefault(context.binding, set()).add(result["import_ref"])
    return result
