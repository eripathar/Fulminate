from __future__ import annotations

import io
import zipfile
from pathlib import Path

from Application.processing.parsers import (
    GSTR1Metadata,
    extract_gstr1_metadata,
    flatten_gstr1,
)
from Application.processing.source_files.read_files import read_source_bytes, validate_archive

_SUPPORTED_SUFFIXES = {".zip", ".json"}
_MAX_MEMBER_BYTES = 500 * 1024 * 1024


def validate_gstr1_file(path: Path) -> GSTR1Metadata:
    resolved = Path(path).resolve()
    if not resolved.is_file():
        raise ValueError(f"File does not exist: {resolved}")
    if resolved.suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise ValueError("GSTR-1 manual files must be GST portal ZIP or JSON files")
    if resolved.suffix.lower() == ".zip":
        _validate_zip_structure(resolved)
    return extract_gstr1_metadata(_as_parser_payload(resolved))


def _validate_zip_structure(path: Path) -> None:
    try:
        content = read_source_bytes(path)
        validate_archive(content, gstr1=True)
        with zipfile.ZipFile(io.BytesIO(content), "r") as archive:
            members = [item for item in archive.infolist() if not item.is_dir()]
            if len(members) > 100:
                raise ValueError("GSTR-1 ZIP contains too many files")
            json_members = [item for item in members if item.filename.lower().endswith(".json")]
            if len(json_members) != 1:
                raise ValueError("GSTR-1 ZIP must contain exactly one JSON file")
            if any(item.flag_bits & 0x1 for item in members):
                raise ValueError("Encrypted GSTR-1 ZIP files are not supported")
            if any(Path(item.filename).suffix.lower() in {".zip", ".rar", ".7z"} for item in members):
                raise ValueError("Nested archives are not supported")
            if any(item.file_size > _MAX_MEMBER_BYTES for item in members):
                raise ValueError("A GSTR-1 ZIP member exceeds the 500 MB limit")
            if sum(item.file_size for item in members) > _MAX_MEMBER_BYTES:
                raise ValueError("GSTR-1 ZIP expands beyond the 500 MB limit")
    except zipfile.BadZipFile as exc:
        raise ValueError("GSTR-1 ZIP is invalid or corrupt") from exc


def flatten_gstr1_file(path: Path) -> list[dict[str, object]]:
    resolved = Path(path).resolve()
    validate_gstr1_file(resolved)
    return flatten_gstr1(_as_parser_payload(resolved))


def _as_parser_payload(path: Path) -> bytes:
    from Application.processing.source_files.gstr1_sets import parser_bytes
    content = parser_bytes(path) if path.suffix.lower() == '.zip' else read_source_bytes(path)
    if path.suffix.lower() == ".zip":
        return content
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(path.name, content)
    return buffer.getvalue()


__all__ = ["flatten_gstr1_file", "validate_gstr1_file"]
