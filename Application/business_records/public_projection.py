"""Resource and credential projection shared by public operation results.

Business keys and values remain owned by their canonical result models. This
projection copies data; internal results and desktop diagnostics are untouched.
"""
from __future__ import annotations

import re
from typing import Any

_PRIVATE_FIELDS = frozenset({
    "path", "paths", "base_dir", "directory", "root", "download_root", "db_path",
    "password", "credentials", "credential", "authorization", "locator", "raw_session",
    "session_id", "session", "token", "cookies", "cookie", "username", "login_id",
})
_NATIVE_LOCATION = re.compile(r"[A-Za-z]:[\\/][^\r\n\"<>|]*|\\\\[^\r\n\"<>|]*")
_POSIX_LOCATION = re.compile(r"(?<!\w)/(?:[^/\s]+/)+[^\s]*")
_SECRET_ASSIGNMENT = re.compile(r"(?i)\b(password|token|cookie|authorization)\s*[:=]\s*\S+")
_DIAGNOSTIC_FIELDS = frozenset({"message", "messages", "last_message", "error", "errors", "warning", "warnings", "reason"})


def public_business_value(value: Any, *, diagnostic: bool = False) -> Any:
    if isinstance(value, dict):
        return {key: public_business_value(item, diagnostic=diagnostic or diagnostic_field(str(key)))
                for key, item in value.items()
                if not private_resource_field(str(key))}
    if isinstance(value, (tuple, list)):
        return [public_business_value(item, diagnostic=diagnostic) for item in value]
    if isinstance(value, str):
        # Slash-delimited invoice/reference values can resemble POSIX paths.
        # Only diagnostic text has native POSIX locations replaced.
        if diagnostic:
            value = _POSIX_LOCATION.sub("[runtime file]", value)
        return _SECRET_ASSIGNMENT.sub("[private value]", _NATIVE_LOCATION.sub("[runtime file]", value))
    return value


def private_resource_field(key: str) -> bool:
    normalized = _normalized_field(key)
    return (normalized in _PRIVATE_FIELDS
            or normalized.endswith(("_path", "_paths", "_dir", "_directory", "_root"))
            or any(marker in normalized.split("_") for marker in ("password", "cookies", "cookie", "tokens", "token", "credentials", "credential")))


def diagnostic_field(key: str) -> bool:
    normalized = _normalized_field(key)
    return (normalized in _DIAGNOSTIC_FIELDS or "diagnostic" in normalized
            or normalized.endswith(("_message", "_messages", "_error", "_errors", "_warning", "_warnings")))


def _normalized_field(key: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key).casefold().replace(" ", "_")
