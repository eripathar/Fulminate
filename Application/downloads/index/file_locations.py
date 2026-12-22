from __future__ import annotations

from pathlib import Path, PureWindowsPath

from .file_records import StaleAvailabilityIndexError


def client_folder(download_root: Path, gstin_folder: str) -> Path:
    root = Path(download_root).expanduser().resolve()
    folder = str(gstin_folder or "").strip()
    if not folder or folder in {".", ".."} or any(char in folder for char in '/\\:'):
        raise ValueError("Choose a valid client folder.")
    candidate = (root / folder).resolve()
    if candidate != root / folder:
        raise ValueError("The client folder is outside the Downloads location.")
    return candidate


def availability_db_path(download_root: Path, gstin_folder: str) -> Path:
    client = client_folder(download_root, gstin_folder)
    database = (client / "database" / "client.sqlite3").resolve()
    if not database.is_relative_to(client):
        raise ValueError("The index is outside the selected client folder.")
    return database


def encode_file_path_for_storage(download_root: Path, file_path: str | Path) -> str:
    root = Path(download_root).expanduser().resolve()
    candidate = Path(file_path).expanduser().resolve()
    if not candidate.is_relative_to(root) or candidate == root:
        raise ValueError("The file is outside the Downloads location.")
    return candidate.relative_to(root).as_posix()


def decode_file_path_from_storage(
    download_root: Path, stored_value: str | Path, *, gstin_folder: str = "",
) -> tuple[str, bool]:
    root = Path(download_root).expanduser().resolve()
    token = str(stored_value or "").strip()
    if not token:
        raise StaleAvailabilityIndexError("The index contains an invalid file location. Rescan files.")
    absolute = Path(token).is_absolute() or PureWindowsPath(token).is_absolute()
    candidate = (Path(token) if absolute else root / token.replace("\\", "/")).resolve()
    boundary = client_folder(root, gstin_folder) if gstin_folder else root
    if not candidate.is_relative_to(boundary) or candidate == boundary:
        raise StaleAvailabilityIndexError(
            "The index contains a file outside the current portable root or selected client. Rescan files."
        )
    return str(candidate), absolute
