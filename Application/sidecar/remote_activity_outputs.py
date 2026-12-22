"""Publish declared current-run outputs after resolving a trusted Activity record."""
from pathlib import Path
from dataclasses import replace
import mimetypes

from Application.sidecar.remote_files import private_path
from Application.sidecar.remote_permissions import TransferError
from Application.sidecar.remote_reco_operations import processing_binding, remote_job_identity


def activity_job(record, *, ledger_available=False):
    # Only live shared stores are consulted. Persisted history and browser-supplied
    # native job IDs never grant access to an output.
    if record.source_type == "reco":
        from Application.sidecar.reco_coordination import reco_job_manager
        store = reco_job_manager.jobs
    elif record.source_type == "conso":
        from Application.sidecar.conso_jobs import _CONSO_JOBS
        store = _CONSO_JOBS
    elif record.source_type == "ledger" and ledger_available:
        from Application.sidecar.routes.ledgers import _JOBS
        store = _JOBS
    else:
        return None
    return store.get(record.source_job_id)


def can_access_activity_job(services, context, record, *, ledger_available=False) -> bool:
    if record.source_type not in {"reco", "conso", "ledger"}:
        return True
    job = activity_job(record, ledger_available=ledger_available)
    if record.source_type == "ledger":
        portal = getattr(services, "portal_operations", None)
        binding = next((item.binding for item in tuple(portal.records.values())
                        if item.kind == "ledger" and item.resource_id == record.source_job_id), None) if portal else None
    else:
        binding = processing_binding(services, record.source_job_id)
    identity = remote_job_identity(job, binding)
    if identity is None:
        return True  # Host-started business Activity is explicitly shared by client grant.
    if not identity["client_id"] or identity["client_id"] != record.client_id:
        return False
    scoped = replace(context, client_id=record.client_id)
    return ((binding is None or scoped.owns(binding)) and
            (scoped.is_admin or bool(identity["owner"] and scoped.principal_id == f"user:{identity['owner']}")))


def activity_output_paths(record, root: Path, folder: str, *, ledger_available: bool = False) -> list[Path]:
    job = activity_job(record, ledger_available=ledger_available)
    if (job is None or job.get("gstin_folder") != folder
            or not job.get("download_root")
            or Path(job["download_root"]).resolve() != root.resolve()
            or job.get("status") != "done"):
        return []
    paths = list(job.get("output_paths") or [])
    if job.get("output_path"):
        paths.append(job["output_path"])
    result = job.get("result") or {}
    if isinstance(result, dict) and result.get("output_path"):
        paths.append(result["output_path"])
    # Do not scan directories or invent extra outputs. Every file was declared by
    # its business operation and must remain inside this exact customer's folder.
    return [private_path(root / folder, Path(path)) for path in dict.fromkeys(paths)]


def publish_activity_outputs(services, context, record, root: Path, folder: str,
                             *, ledger_available: bool = False) -> list[dict]:
    if (not context.client_id or record.client_id != context.client_id
            or not can_access_activity_job(services, context, record, ledger_available=ledger_available)):
        raise TransferError("The selected business output is unavailable.")
    paths = activity_output_paths(record, root, folder, ledger_available=ledger_available)
    if not paths:
        return []
    cache = getattr(services, "activity_output_handles", None)
    if cache is None:
        cache = services.activity_output_handles = {}
    key = context.binding, record.activity_id
    if key not in cache:
        from Application.sidecar.completed_output_identity import verify_completed_output
        descriptors = []
        for path in paths:
            entry = services.outputs.publish(context, record.activity_id, root, path,
                media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            verify_completed_output(activity_job(record, ledger_available=ledger_available), entry)
            descriptors.append(entry.descriptor())
        cache[key] = descriptors
    return cache[key]
