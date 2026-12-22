"""Login-related actions.

Handles portal login, client selection, and profile management.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, List, Optional, Tuple

from Application.path_layout import raw_returns_dir
from Application.processing.ingestion.discovery import detect_gstin_folders

if TYPE_CHECKING:
    from Application.browser_core.client_profile_store import ClientProfileStore


@dataclass
class LoginResult:
    """Result of a login operation."""
    success: bool
    message: str = ""
    gstin: str = ""
    error: Optional[str] = None


@dataclass
class ClientListResult:
    """Result of loading client list."""
    clients: List[str]
    default_client: str = ""


def get_gstin_folders(downloads_dir: str) -> List[str]:
    """Get all GSTIN folders in the downloads directory.

    Args:
        downloads_dir: Path to Downloads directory.

    Returns:
        List of folder names (GSTIN_TradeName format).
    """
    if not downloads_dir or not os.path.isdir(downloads_dir):
        return []
    return detect_gstin_folders(downloads_dir)


def parse_gstin_from_folder(folder_name: str) -> str:
    """Extract GSTIN from folder name (GSTIN_TradeName format).

    Args:
        folder_name: Folder name like '33ZZZCZ0000Z1Z8_COMPANY_NAME'.

    Returns:
        The 15-character GSTIN portion.
    """
    if "_" in folder_name:
        return folder_name.split("_")[0]
    return folder_name[:15] if len(folder_name) >= 15 else folder_name


def get_fy_options_for_gstin(downloads_dir: str, gstin_folder: str) -> List[str]:
    """Get available financial year folders for a GSTIN.

    Args:
        downloads_dir: Path to Downloads directory.
        gstin_folder: GSTIN folder name.

    Returns:
        List of FY strings like '2024-25'.
    """
    gstin_path = Path(downloads_dir) / gstin_folder
    if not gstin_path.is_dir():
        return []
    fy_list = []
    scan_roots = [gstin_path]
    nested_raw_returns = raw_returns_dir(Path(downloads_dir), gstin_folder)
    if nested_raw_returns.is_dir():
        scan_roots.append(nested_raw_returns)

    for scan_root in scan_roots:
        for name in os.listdir(scan_root):
            # FY format: YYYY-YY (e.g., 2024-25)
            if len(name) == 7 and name[4] == "-":
                try:
                    int(name[:4])
                    int(name[5:7])
                    fy_list.append(name)
                except ValueError:
                    pass
    return sorted(set(fy_list), reverse=True)


def load_client_profile(
    profile_store: "ClientProfileStore",
    gstin_folder: str,
) -> Optional[Tuple[str, str]]:
    """Load saved credentials for a client.

    Args:
        profile_store: Profile store instance.
        gstin_folder: GSTIN folder name.

    Returns:
        Tuple of (username, password) or None if not found.
    """
    gstin = parse_gstin_from_folder(gstin_folder)
    profile = profile_store.get_profile(gstin)
    if profile:
        return profile.get("username"), profile.get("password")
    return None


def save_client_profile(
    profile_store: "ClientProfileStore",
    gstin_folder: str,
    username: str,
    password: str,
) -> None:
    """Save credentials for a client.

    Args:
        profile_store: Profile store instance.
        gstin_folder: GSTIN folder name.
        username: Portal username.
        password: Portal password.
    """
    gstin = parse_gstin_from_folder(gstin_folder)
    profile_store.save_profile(gstin, {"username": username, "password": password})


class LoginActions:
    """Actions related to login and client management."""

    def __init__(
        self,
        downloads_dir: str,
        profile_store: Optional["ClientProfileStore"] = None,
        progress_callback: Optional[Callable[[str], None]] = None,
    ):
        self._downloads_dir = downloads_dir
        self._profile_store = profile_store
        self._progress_callback = progress_callback or (lambda _: None)

    def refresh_client_list(self) -> ClientListResult:
        """Reload client list from downloads directory."""
        folders = get_gstin_folders(self._downloads_dir)
        default = folders[0] if folders else ""
        return ClientListResult(clients=folders, default_client=default)

    def get_fy_options(self, gstin_folder: str) -> List[str]:
        """Get available FY options for a GSTIN."""
        return get_fy_options_for_gstin(self._downloads_dir, gstin_folder)

    def load_credentials(self, gstin_folder: str) -> Optional[Tuple[str, str]]:
        """Load saved credentials for a client."""
        if not self._profile_store:
            return None
        return load_client_profile(self._profile_store, gstin_folder)

    def save_credentials(self, gstin_folder: str, username: str, password: str) -> None:
        """Save credentials for a client."""
        if not self._profile_store:
            return
        save_client_profile(self._profile_store, gstin_folder, username, password)
