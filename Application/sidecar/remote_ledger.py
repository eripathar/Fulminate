"""Owned ledger exports, with server-resolved sources and safe outputs."""
from pathlib import Path

from Application.sidecar.remote_portal import portal_operations, require_module


async def start_ledger(request, services, context, payload: dict) -> dict:
    require_module(request, "ledgers")
    from Application.sidecar.routes.remote import selected_customer
    from Application.sidecar.routes.ledgers import start_ledger_operation
    from Application.sidecar.models import LedgerExportStartRequest
    root, folder = selected_customer(request, context.client_id)
    payload.pop("client_id", None)
    state = portal_operations(services)
    def publish(job_id, path):
        state.outputs[job_id] = [services.outputs.publish(context, job_id, root, path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet").descriptor()]
    result = await start_ledger_operation(LedgerExportStartRequest(base_dir=str(root), gstin_folder=folder,
        **payload), native_open=False, on_output=publish, track_task=state.track, remote_context=context)
    return ledger_status(context, services, state.bind(context, "ledger", result.job_id))


def ledger_status(context, services, key: str) -> dict:
    from Application.sidecar.routes.ledgers import _JOBS
    state = portal_operations(services)
    job_id = state.resolve(context, key, "ledger")
    job = _JOBS[job_id]
    status = job["status"]
    return {"job_id": key, "status": status, "message": "Ledger export " + status + ".",
            "output_name": Path(job["output_path"]).name if job.get("output_path") else None,
            "outputs": state.outputs.get(job_id, []),
            "errors": ["Ledger export failed. Review selected files on the runtime machine."]
            if job.get("errors") else [], "warnings": ["Some selected files need review."]
            if job.get("warnings") else []}
