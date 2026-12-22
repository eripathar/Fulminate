"""Public view of the existing download item tracker; no download decisions."""
from typing import Any

from Application.sidecar.workflow_progress import (
    ACTIVITY_LIMIT, ProgressActivity, WorkflowProgress, lifecycle_state, safe_message,
)


def active_download_summary(
    jobs: dict[str, dict[str, Any]], *, client_id: str, login_id: str, portal_type: str,
) -> dict[str, Any] | None:
    """Return only request-derived data that is safe to show in a busy dialog."""
    for job_id, job in jobs.items():
        if (
            str(job.get("client_id", "")) == client_id
            and str(job.get("login_id", "")) == login_id
            and str(job.get("portal_type", "")) == portal_type
            and str(job.get("status", "")) in {"running", "background"}
        ):
            return {
                "job_id": job_id,
                "status": str(job.get("status", "running")),
                "return_keys": list(job.get("return_keys", [])),
                "periods": list(job.get("periods", [])),
            }
    return None


def download_progress(status) -> WorkflowProgress:
    states = {"queued": "upcoming", "running": "running", "pending": "running",
              "success": "completed", "skipped": "skipped", "failed": "failed"}
    issues = bool(status.errors or status.index_error)
    state = lifecycle_state(status.status)
    if status.status == "done" or status.completed_with_item_errors:
        state = "issues" if issues else "completed"
    details = [ProgressActivity(key=f"download-{i}", message=safe_message(
        f"{item.column_key} | {item.period} | {item.message or item.status}"), state=states.get(item.status))
        for i, item in enumerate(list(status.item_results.values())[-ACTIVITY_LIMIT:])]
    if not details and status.message:
        details = [ProgressActivity(key="download-message", message=safe_message(status.message), state=state)]
    current = next((item.key for item in details if item.state == "running"), details[-1].key if details else None)
    if current and state in {"waiting", "stopping", "stopped", "failed"}:
        next(item for item in details if item.key == current).state = state
    return WorkflowProgress(activities=details, current=current,
                            needs_attention=issues or any(item.state == "failed" for item in details))
