from __future__ import annotations

import re
from typing import Any, Mapping

_SENSITIVE_KEYS = {
    "password",
    "pwd",
    "token",
    "secret",
    "cookie",
    "cookies",
    "authorization",
    "session",
    "session_id",
    "gstin",
    "username",
    "file",
    "files",
    "file_path",
    "output_path",
    "path",
}
_GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b", re.IGNORECASE)


def redact_runtime_value(value: Any, *, key: str = "") -> Any:
    normalized_key = str(key).strip().lower()
    if normalized_key in _SENSITIVE_KEYS or any(part in normalized_key for part in ("password", "token", "cookie")):
        return "[redacted]"
    if isinstance(value, Mapping):
        return {str(item_key): redact_runtime_value(item, key=str(item_key)) for item_key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_runtime_value(item) for item in value]
    if isinstance(value, str):
        return _GSTIN_RE.sub("[gstin]", value)
    return value


def sanitize_proposal_arguments(value: Any) -> Any:
    sanitized = redact_runtime_value(value)
    if isinstance(sanitized, dict):
        target = sanitized.get("target")
        if isinstance(target, str):
            sanitized["target"] = "[redacted-target]"
        if isinstance(target, dict) and str(target.get("kind", "")) != "current_client":
            target["value"] = "[redacted-target]"
    return sanitized
