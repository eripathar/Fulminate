"""Protect storage identity when older preference snapshots save settings."""
import json
from pathlib import Path


def preserve_storage_settings(path: Path, incoming: dict) -> dict:
    if not path.exists():
        return incoming
    raw = path.read_text(encoding="utf-8-sig").strip()
    previous = json.loads(raw) if raw else {}
    selected = previous.get("storage_root") or previous.get("storage root")
    if not selected:
        return incoming
    result = dict(incoming)
    for key in ("storage_root", "workspace_id"):
        alias = key.replace("_", " ")
        saved = previous.get(key) or previous.get(alias)
        proposed = result.get(key) or result.get(alias)
        if proposed and saved and str(proposed) != str(saved):
            raise ValueError("Storage location and identity cannot be changed while Fulminate is running.")
        if saved:
            result.pop(alias, None)
            result[key] = saved
    return result
