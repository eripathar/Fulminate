"""Manually entered communication contact for a client folder.

Kept in its own file beside the portal profile so portal sync and profile
history never read or overwrite it. Contact values are never logged.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from Application.path_layout import contact_person_path

SCHEMA_VERSION = 1
MAX_LENGTHS = {"salutation": 30, "name": 120, "mobile": 20, "email": 254, "source": 160}
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
MOBILE_PATTERN = re.compile(r"^\+?[0-9][0-9 ()-]{5,18}[0-9]$")


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def normalize_contact(payload: dict[str, Any]) -> dict[str, str]:
    """Validate a contact; raise ValueError with a plain-language message."""
    contact = {key: _clean(payload.get(key)) for key in MAX_LENGTHS}
    contact["name"] = contact["name"].rstrip(",").strip()
    if not contact["name"]:
        raise ValueError("Enter the contact person's name.")
    for key, limit in MAX_LENGTHS.items():
        if len(contact[key]) > limit:
            raise ValueError(f"The contact {key} is too long.")
    if contact["email"] and not EMAIL_PATTERN.match(contact["email"]):
        raise ValueError("Enter a valid email address or leave it blank.")
    if contact["mobile"] and not MOBILE_PATTERN.match(contact["mobile"]):
        raise ValueError("Enter a valid mobile number or leave it blank.")
    return contact


def read_contact_person(base_dir: Path, gstin_folder: str) -> dict[str, str] | None:
    path = contact_person_path(base_dir, gstin_folder)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        return None
    try:
        return {**normalize_contact(data.get("contact") or {}), "updated_at": _clean(data.get("updated_at"))}
    except ValueError:
        return None


def write_contact_person(base_dir: Path, gstin_folder: str, payload: dict[str, Any]) -> dict[str, str]:
    contact = normalize_contact(payload)
    updated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    path = contact_person_path(base_dir, gstin_folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"schema_version": SCHEMA_VERSION, "updated_at": updated_at, "contact": contact}
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(document, handle, ensure_ascii=False, indent=2)
        except Exception:
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
    return {**contact, "updated_at": updated_at}


def delete_contact_person(base_dir: Path, gstin_folder: str) -> None:
    contact_person_path(base_dir, gstin_folder).unlink(missing_ok=True)
