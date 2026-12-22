"""The actual package message list, without generated summary stages."""
from Application.sidecar.workflow_progress import message_progress


def build_package_progress(job: dict) -> dict:
    rows = list(job["rows"].values())
    issues = job["status"] in {"failed", "completed_with_issues"} or any(
        row.get("status") in {"failed", "blocked"} or row.get("issues") for row in rows)
    return message_progress(job.get("messages", []), job["status"], needs_attention=issues).model_dump(mode="json")
