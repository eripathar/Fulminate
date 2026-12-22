"""Privacy-safe, model-neutral records of chat tool outcomes."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


_SENSITIVE_KEYS = {"gstin", "password", "token", "cookie", "session_id", "username", "email", "mobile"}


def append_task(history_file: Path, *, tool_name: str, status: str, input_data: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Append a redacted outcome; source files and reco artifacts stay in normal workflow folders."""
    record = {
        "task_id": str(uuid4()),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "tool_name": str(tool_name).strip(),
        "status": str(status).strip(),
        "input": _redact(input_data),
        "result": _redact(result),
    }
    history_file.parent.mkdir(parents=True, exist_ok=True)
    with history_file.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return record


def _redact(value: Any, *, key: str = "") -> Any:
    if key.lower() in _SENSITIVE_KEYS:
        return "[redacted]"
    if isinstance(value, dict):
        return {str(item_key): _redact(item_value, key=str(item_key)) for item_key, item_value in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value
