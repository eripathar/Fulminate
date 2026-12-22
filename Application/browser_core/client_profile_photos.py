"""Verified certificate-photo associations for the read-only client profile view."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable

from Application.path_layout import client_profile_contact_photo_map_path, client_profile_contact_photos_dir


def normalize_contact_name(value: object) -> str:
    return "".join(char for char in str(value or "").upper() if char.isalnum())


def _is_certificate_name_char(char: dict[str, Any]) -> bool:
    color = char.get("non_stroking_color")
    return isinstance(color, tuple) and len(color) == 3 and color[0] == 0 and color[1] == 0 and color[2] == 0.6


def _name_aligned_with_photo(page: Any, image: dict[str, Any]) -> str:
    image_top = float(image.get("top") or 0)
    image_right = float(image.get("x1") or 0)
    letters = [
        char for char in page.chars
        if image_top - 2 <= float(char.get("top") or 0) <= image_top + 16
        and float(char.get("x0") or 0) >= max(300, image_right + 120)
        and _is_certificate_name_char(char)
    ]
    letters.sort(key=lambda char: float(char.get("x0") or 0))
    return "".join(str(char.get("text") or "") for char in letters).strip()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
        temporary = Path(handle.name)
    os.replace(temporary, path)


def save_verified_contact_photos(certificate_path: Path, base_dir: Path, gstin_folder: str, contacts: Iterable[dict[str, Any]]) -> dict[str, str]:
    """Extract only image/name pairs that share an Annexure B certificate row exactly."""
    names = {normalize_contact_name(row.get("name")): str(row.get("name") or "").strip() for row in contacts if normalize_contact_name(row.get("name"))}
    if not names:
        return {}
    try:
        import io
        import pdfplumber
        from PIL import Image
    except Exception:
        return {}

    verified: dict[str, str] = {}
    photo_dir = client_profile_contact_photos_dir(base_dir, gstin_folder)
    try:
        with pdfplumber.open(str(certificate_path)) as document:
            for page in document.pages:
                text = (page.extract_text() or "").lower()
                if "details of managing" not in text and "details of proprietor" not in text and "details of partner" not in text:
                    continue
                for image in page.images:
                    width, height = image.get("srcsize") or (0, 0)
                    if min(int(width), int(height)) < 80 or float(image.get("top") or 0) < 120:
                        continue
                    name_key = normalize_contact_name(_name_aligned_with_photo(page, image))
                    if not name_key or name_key not in names or name_key in verified:
                        continue
                    stream = image.get("stream")
                    if stream is None:
                        continue
                    raw = stream.get_data()
                    picture = Image.open(io.BytesIO(raw))
                    if (picture.format or "").upper() != "JPEG":
                        continue
                    filename = f"{hashlib.sha256(raw).hexdigest()[:24]}.jpg"
                    destination = photo_dir / filename
                    photo_dir.mkdir(parents=True, exist_ok=True)
                    if not destination.exists():
                        destination.write_bytes(raw)
                    verified[name_key] = filename
    except Exception:
        return {}
    if verified:
        _atomic_write_json(client_profile_contact_photo_map_path(base_dir, gstin_folder), {"version": "contact_photos.v1", "people": verified})
    return verified


def load_verified_contact_photo_data_urls(base_dir: Path, gstin_folder: str, contacts: Iterable[dict[str, Any]]) -> dict[str, str]:
    allowed = {normalize_contact_name(row.get("name")) for row in contacts if normalize_contact_name(row.get("name"))}
    try:
        mapping = json.loads(client_profile_contact_photo_map_path(base_dir, gstin_folder).read_text(encoding="utf-8"))
        people = mapping.get("people") if isinstance(mapping, dict) else {}
        if not isinstance(people, dict):
            return {}
        photo_dir = client_profile_contact_photos_dir(base_dir, gstin_folder)
        result: dict[str, str] = {}
        for name_key, filename in people.items():
            if name_key not in allowed or not isinstance(filename, str) or Path(filename).name != filename:
                continue
            raw = (photo_dir / filename).read_bytes()
            if raw:
                result[name_key] = f"data:image/jpeg;base64,{base64.b64encode(raw).decode('ascii')}"
        return result
    except (OSError, TypeError, ValueError):
        return {}
