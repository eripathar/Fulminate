"""Actual reconciliation messages; continuation follows the validated review session."""
from pathlib import Path
import re

from Application.sidecar.workflow_progress import WorkflowProgress, message_progress


def build_reco_progress(job: dict, payload: dict, messages: list[str]) -> WorkflowProgress:
    source = job.get("progress_prepare_messages", [])
    issues = job.get("status") == "error" or bool(payload.get("warnings") or job.get("warnings")
                                                or job.get("source_warnings") or job.get("errors"))
    previous = str(job.get("activity_previous") or "")
    started = re.fullmatch(r"Checking ([A-Za-z]{3} \d{4}|GSTR 3B) file\.\.\.", previous)
    finished = re.fullmatch(r"([A-Za-z]{3} \d{4}|GSTR 3B) (checked|file could not be checked)", messages[0]) if messages else None
    lookbehind = [previous] if started and finished and started.group(1) == finished.group(1) else []
    keys = [f"prepare-{index}" for index in range(len(source))] + ([f"message-{int(job.get('activity_dropped', 0)) - 1}"] if lookbehind else []) + [
        f"message-{int(job.get('activity_dropped', 0)) + index}" for index in range(len(messages))
    ]
    return message_progress([*source, *lookbehind, *messages], str(job.get("status")), needs_attention=issues,
                            limit=200, keys=keys, periods=job.get("activity_periods"))


def initialize_reco_progress(job: dict, request, mode: str, jobs: dict) -> None:
    job["reco_kind"] = request.reco_kind
    job["activity_periods"] = list(getattr(request, "periods", None) or [])
    if mode != "run":
        return
    # The run request's review session has already passed canonical validation.
    source = jobs.get(job.get("review_source_session_id"), {})
    if (source.get("reco_kind") == request.reco_kind and source.get("status") == "awaiting_input"
            and source.get("gstin_folder") == str(request.gstin_folder or "")
            and source.get("download_root") == str(Path(request.base_dir).resolve())):
        job["progress_prepare_messages"] = list(source.get("messages", []))[-100:]
