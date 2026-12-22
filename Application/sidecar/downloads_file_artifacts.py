"""Permanent file identity resolution, with revision-checked legacy matrix actions."""

from __future__ import annotations

import base64
from pathlib import Path


class ArtifactResolutionError(Exception):
    """Raised when an artifact ID cannot be resolved to a file."""
    pass


def encode_artifact_id(period: str, column_key: str, file_index: int) -> str:
    """Encode (period, columnKey, fileIndex) into a base64 artifact ID."""
    parts = f"{period}|{column_key}|{file_index}"
    return base64.b64encode(parts.encode()).decode()


def decode_artifact_id(artifact_id: str) -> tuple[str, str, int]:
    """Decode a base64 artifact ID into (period, columnKey, fileIndex)."""
    try:
        decoded = base64.b64decode(artifact_id.encode()).decode()
        parts = decoded.split("|")
        if len(parts) != 3:
            raise ValueError("Invalid artifact format")
        period, column_key, file_index_str = parts
        return period, column_key, int(file_index_str)
    except Exception as exc:
        raise ArtifactResolutionError("Invalid file selection.") from exc


def resolve_artifact_file(
    download_root: Path, gstin_folder: str, artifact_id: str, *, expected_revision: str = "",
) -> Path:
    """Resolve permanent IDs; legacy positions require the displayed revision."""
    from uuid import UUID
    from Application.downloads.availability_store import availability_db_path, read_client_snapshot
    from Application.downloads.index.register_saved_files import file_hash
    from Application.downloads.index.file_locations import client_folder
    try:
        client = client_folder(download_root, gstin_folder)
        snapshot = read_client_snapshot(availability_db_path(download_root, gstin_folder), download_root, gstin_folder)
        rows, revision = snapshot.rows, snapshot.revision
        try:
            UUID(artifact_id)
            matches = [row for row in rows if row[16] == artifact_id]
        except ValueError:
            if not expected_revision or expected_revision != revision:
                raise ArtifactResolutionError("The file selection is out of date. Reload Downloads and select the file again.")
            period, column_key, index = decode_artifact_id(artifact_id)
            candidates = [row for row in rows if row[4] == period and row[5] == column_key][:4]
            matches = [candidates[index]] if 0 <= index < len(candidates) else []
        if len(matches) != 1 or matches[0][10] != "available":
            raise ArtifactResolutionError("This file is no longer available. Rescan files and select it again.")
        row = matches[0]
        path = Path(row[0]).resolve()
        if not path.is_relative_to(client) or not path.is_file():
            raise ArtifactResolutionError("This file is missing or outside the selected client folder. Rescan files.")
        if path.stat().st_size != row[9] or file_hash(path) != row[17]:
            raise ArtifactResolutionError("This file changed after it was indexed. Rescan files and select it again.")
        return path
    except ArtifactResolutionError:
        raise
    except Exception as exc:
        raise ArtifactResolutionError("This file could not be resolved safely. Rescan files and try again.") from exc
