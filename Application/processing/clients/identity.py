from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from .folders import extract_gstin_from_folder, resolve_existing_folder_for_gstin


@dataclass(frozen=True)
class ClientIdentity:
    gstin: str = ""
    gstin_folder: str = ""
    legal_name: str = ""
    trade_name: str = ""
    display_name: str = ""


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _folder_suffix_name(folder_name: str) -> str:
    folder = str(folder_name or "").strip()
    if "_" not in folder:
        return ""
    return folder.split("_", 1)[1].replace("_", " ").strip()


def _identity_from_snapshot(snapshot: Dict[str, Any]) -> Dict[str, str]:
    identity = snapshot.get("identity") if isinstance(snapshot, dict) else {}
    if not isinstance(identity, dict):
        identity = {}
    legal_name = _clean_text(identity.get("legal_name"))
    trade_name = _clean_text(identity.get("trade_name"))
    return {
        "gstin": _clean_text(identity.get("gstin")),
        "legal_name": legal_name,
        "trade_name": trade_name,
        "display_name": trade_name or legal_name,
    }


def resolve_client_identity(base_dir: Path, gstin_folder: str = "", gstin: str = "") -> ClientIdentity:
    download_root = Path(base_dir).expanduser().resolve()
    requested_folder = str(gstin_folder or "").strip()
    requested_gstin = str(gstin or "").strip().upper()

    inferred_gstin = requested_gstin or extract_gstin_from_folder(requested_folder)
    canonical_folder = requested_folder
    if inferred_gstin:
        canonical_folder = resolve_existing_folder_for_gstin(download_root, inferred_gstin) or canonical_folder or inferred_gstin

    legal_name = ""
    trade_name = ""
    display_name = ""
    snapshot = None
    if canonical_folder:
        try:
            from Application.browser_core.client_profile_store import load_profile_snapshot

            snapshot = load_profile_snapshot(download_root / canonical_folder)
        except Exception:
            snapshot = None

    if isinstance(snapshot, dict):
        profile_identity = _identity_from_snapshot(snapshot)
        inferred_gstin = inferred_gstin or profile_identity.get("gstin", "")
        legal_name = profile_identity.get("legal_name", "")
        trade_name = profile_identity.get("trade_name", "")
        display_name = profile_identity.get("display_name", "")

    suffix_source = requested_folder if "_" in requested_folder else (canonical_folder or requested_folder)
    suffix_name = _folder_suffix_name(suffix_source)
    if not display_name:
        display_name = suffix_name
    if not legal_name:
        legal_name = suffix_name

    final_folder = canonical_folder or requested_folder or inferred_gstin
    final_gstin = inferred_gstin or extract_gstin_from_folder(final_folder)
    return ClientIdentity(
        gstin=final_gstin,
        gstin_folder=final_folder,
        legal_name=legal_name,
        trade_name=trade_name,
        display_name=display_name,
    )


def resolve_client_display_name(base_dir: Path, gstin_folder: str = "", gstin: str = "") -> str:
    return resolve_client_identity(base_dir, gstin_folder=gstin_folder, gstin=gstin).display_name


def resolve_client_legal_name(base_dir: Path, gstin_folder: str = "", gstin: str = "") -> str:
    identity = resolve_client_identity(base_dir, gstin_folder=gstin_folder, gstin=gstin)
    return identity.legal_name or identity.display_name
