from __future__ import annotations

from collections import deque
from pathlib import Path
from time import perf_counter
from typing import Any, Dict

from Application.business_rules.optional_action_rules import reco_available_actions
from Application.business_records.public_projection import public_business_value
from Application.sidecar.models import RecoJobStatusResponse
from Application.sidecar.reco_job_store import RecoJobStore, TERMINAL_STATES
from Application.tool_runtime.redaction import redact_runtime_value


def message_identity(message: str) -> tuple[str, str]:
    lines = [line.strip() for line in str(message or "").splitlines() if line.strip()]
    phase = lines[0] if lines else ""
    group = next((line for line in lines if line.startswith("GSTIN group:")), "")
    return phase, group


def append_message(job: Dict[str, Any], message: str) -> None:
    text = str(message or "").strip()
    if not text:
        return
    if text.startswith("FILE_INDEX_WARNING:"):
        job["source_warnings"] = list(dict.fromkeys([*job.get("source_warnings", []), text]))
    job["last_message"] = text
    messages = job.setdefault("messages", deque(maxlen=100))
    identity = message_identity(text)
    if messages and job.get("last_retained_message_identity") == identity:
        messages[-1] = text
    else:
        if getattr(messages, "maxlen", None) and len(messages) == messages.maxlen:
            job["activity_previous"] = str(messages[0])
            job["activity_dropped"] = int(job.get("activity_dropped", 0)) + 1
        messages.append(text)
        job["last_retained_message_identity"] = identity


def initial_message(job_mode: str) -> str:
    return "Preparing reconciliation..." if job_mode == "prepare" else "Starting reconciliation..."


def format_elapsed(seconds: float) -> str:
    whole = max(0, round(seconds))
    return f"{whole // 60}m {whole % 60}s" if whole >= 60 else f"{whole}s"


def append_completed(job: Dict[str, Any]) -> None:
    elapsed = max(0.0, perf_counter() - float(job.get("started_at_monotonic") or perf_counter()))
    append_message(job, f"Completed\nTotal elapsed: {format_elapsed(elapsed)}")


def build_response(job_id: str, job: Dict[str, Any], store: RecoJobStore) -> RecoJobStatusResponse:
    job = dict(job)
    messages = [str(redact_runtime_value(item)) for item in public_business_value(list(job.get("messages") or []), diagnostic=True)]
    last_message = str(job.get("last_message") or (messages[-1] if messages else ""))
    payload = dict(job.get("result") or {})
    if not payload and str(job.get("status")) in TERMINAL_STATES and Path(str(job.get("result_path") or "")).is_file():
        try:
            payload = store.load_result(job_id)
        except Exception:
            payload = {}
    from Application.sidecar.reco_progress import build_reco_progress
    return RecoJobStatusResponse(
        progress=build_reco_progress(job, payload, messages),
        job_id=job_id,
        status=str(job.get("status") or "running"),
        message=str(payload.get("message") or last_message),
        last_message=last_message,
        messages=messages,
        errors=[str(item) for item in list(job.get("errors") or [])],
        warnings=list(dict.fromkeys([str(item) for item in [*(job.get("warnings") or []), *(job.get("source_warnings") or [])]])),
        available_actions=[str(item) for item in list(job.get("available_actions") or [])],
        data=payload or None,
    )


def attach_available_actions(payload: Dict[str, Any], installed_modules: Dict[str, bool]) -> None:
    payload["available_actions"] = []
    if str(payload.get("status") or "").strip().lower() != "awaiting_input":
        return
    data = payload.get("data")
    review_state = data.get("review_state") if isinstance(data, dict) else None
    plan = review_state.get("missing_period_plan") if isinstance(review_state, dict) else None
    if not isinstance(plan, dict):
        if isinstance(review_state, dict):
            review_state["available_actions"] = []
        return
    periods = list(plan.get("periods") or plan.get("missing_periods") or [])
    has_missing = bool(periods or str(plan.get("labels") or "").strip())
    reco_kind = str(data.get("reco_kind") or "").strip().lower()
    actions = reco_available_actions(
        return_type="GSTR2B" if reco_kind == "purchase_vs_2b" else "GSTR1",
        has_missing_periods=has_missing,
        download_pw=bool(installed_modules.get("download-pw")),
        download_api=bool(installed_modules.get("download-api")),
        allow_proceed=True,
    )
    review_state["available_actions"] = actions
    payload["available_actions"] = actions
