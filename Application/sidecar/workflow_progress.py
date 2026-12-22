"""Small public progress snapshots; workflow producers own all state meanings."""
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from Application.business_records.public_projection import public_business_value
from Application.tool_runtime.redaction import redact_runtime_value

ACTIVITY_LIMIT = 100
ActivityState = Literal["upcoming", "running", "waiting", "completed", "issues", "failed", "skipped", "stopping", "stopped"]


class ProgressActivity(BaseModel):
    key: str
    message: str
    state: ActivityState | None = None


class WorkflowProgress(BaseModel):
    activities: list[ProgressActivity] = Field(default_factory=list)
    current: str | None = None
    needs_attention: bool = False
    month_progress: dict[str, int] | None = None


class WorkflowProgressResponse(BaseModel):
    progress: WorkflowProgress | None = None


def safe_message(value: object) -> str:
    """New diagnostic text always uses both existing public projections."""
    return str(redact_runtime_value(public_business_value(str(value or ""), diagnostic=True)))


def message_progress(messages, status: str, *, needs_attention: bool = False, limit: int = ACTIVITY_LIMIT,
                     keys: list[str] | None = None, periods: list[str] | None = None) -> WorkflowProgress:
    activities = []
    values = list(messages)
    start = max(0, len(values) - max(1, min(limit, 200)))
    if start and re.fullmatch(r"Checking ([A-Za-z]{3} \d{4}|GSTR 3B) file\.\.\.", str(values[start - 1]).strip()):
        prior = re.fullmatch(r"Checking ([A-Za-z]{3} \d{4}|GSTR 3B) file\.\.\.", str(values[start - 1]).strip())
        outcome = re.fullmatch(r"([A-Za-z]{3} \d{4}|GSTR 3B) (checked|file could not be checked)", str(values[start]).strip())
        if outcome and prior and prior.group(1) == outcome.group(1):
            start -= 1
    retained = [(index, str(value).strip()) for index, value in enumerate(values[start:], start) if str(value).strip()]
    checked: set[str] = set()
    checking_files = False
    has_file_checks = False
    selected = set()
    for period in periods or []:
        try:
            selected.add(datetime.strptime(period, "%m%Y").strftime("%b %Y"))
        except (ValueError, TypeError):
            pass
    for i, (index, text) in enumerate(retained):
        # This is the engine reporter's explicit completion field, not an
        # assumption that arrival of another message completed the old one.
        complete = any(line.strip() == "Status: complete" for line in text.splitlines())
        complete = complete or text.splitlines()[0] == "Completed"
        # An earlier per-group snapshot can also prove that group's work ended.
        # It does not prove that the whole matching stage has completed.
        pairs = re.search(r"^Group pairs:\s*([\d,]+)\s*/\s*([\d,]+)\s*$", text, re.MULTILINE)
        if i < len(retained) - 1 and "GSTIN group:" in text and pairs:
            done, total = (int(value.replace(",", "")) for value in pairs.groups())
            complete = complete or (total > 0 and done == total)
        explicit_error = bool(re.search(r"\bAPI error\b|^error\s*:", text, re.IGNORECASE))
        # _format_collection_summary emits this only after the period parser
        # has returned. A diagnostic suffix means loading finished with issues,
        # not that the month's figures are clean or that reconciliation passed.
        source_summary = re.fullmatch(
            r"2B rows: [A-Za-z]{3} \d{2} \| rows=\d+"
            r"(?P<diagnostics> \| skipped=\d+ \| unsupported_sections=\d+)?", text)
        source_state = ("issues" if source_summary.group("diagnostics") else "completed") if source_summary else None
        if re.fullmatch(r"(?:[A-Za-z]{3} \d{4}|GSTR 3B) (?:checked|— validation ready)", text):
            source_state = "completed"
        elif re.fullmatch(r"(?:[A-Za-z]{3} \d{4}|GSTR 3B) file (?:could not be checked|could not be read|missing)", text):
            source_state = "issues"
        start_check = re.fullmatch(r"Checking ([A-Za-z]{3} \d{4}|GSTR 3B) file\.\.\.", text)
        end_check = re.fullmatch(r"([A-Za-z]{3} \d{4}|GSTR 3B) (checked|file could not be checked)", text)
        previous = retained[i - 1][1] if i else ""
        previous_start = re.fullmatch(r"Checking ([A-Za-z]{3} \d{4}|GSTR 3B) file\.\.\.", previous)
        paired = bool(end_check and previous_start and previous_start.group(1) == end_check.group(1))
        if start_check:
            if not checking_files:
                checked.clear()
            checking_files = has_file_checks = True
        elif end_check and checking_files:
            if paired and end_check.group(2) == "checked" and end_check.group(1) in selected:
                checked.add(end_check.group(1))
        else:
            checking_files = False
        state = "failed" if explicit_error else source_state or ("completed" if complete else None)
        if paired and activities:
            activities[-1].message = safe_message(text)
            activities[-1].state = state
        else:
            key = keys[index] if keys is not None and index < len(keys) else f"message-{index}"
            activities.append(ProgressActivity(key=key, message=safe_message(text), state=state))
    if activities:
        if status in {"awaiting_input", "stopping", "cancelled", "stopped", "failed", "error"}:
            activities[-1].state = lifecycle_state(status)
        elif status in {"complete", "done"}:
            activities[-1].state = "issues" if needs_attention else "completed"
        elif status == "completed_with_issues":
            activities[-1].state = "issues"
        elif activities[-1].state is None:
            activities[-1].state = "running"
    month_progress = {"checked": len(checked), "total": len(selected)} if selected and has_file_checks else None
    return WorkflowProgress(activities=activities, current=activities[-1].key if activities else None,
                            needs_attention=needs_attention, month_progress=month_progress)


def lifecycle_state(status: str, active: ActivityState = "running") -> ActivityState:
    return {"awaiting_input": "waiting", "stopping": "stopping", "cancelled": "stopped",
            "stopped": "stopped", "failed": "failed", "error": "failed"}.get(status, active)
