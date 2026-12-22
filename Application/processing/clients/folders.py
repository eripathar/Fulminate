from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from Application.constants import GSTIN_PATTERN

# GSTIN: 2 digits + 5 uppercase + 4 digits + 1 uppercase + 1 alnum + Z + 1 alnum
_GSTIN_LEN = 15
_GSTIN_RE = re.compile(GSTIN_PATTERN)


def sanitize_trade_name(trade_name: str) -> str:
    """Replace spaces with underscores, remove non-alphanumeric chars."""
    result = trade_name.replace(" ", "_")
    result = re.sub(r"[^A-Za-z0-9_]", "", result)
    result = re.sub(r"_+", "_", result)
    return result.strip("_")


def extract_gstin_from_folder(folder_name: str) -> str:
    """Extract 15-char GSTIN from a GSTIN_TradeName folder name."""
    if "_" in folder_name:
        gstin, _ = folder_name.split("_", 1)
    else:
        gstin = folder_name
    return gstin if _GSTIN_RE.match(gstin) else ""


def is_valid_gstin(gstin: str) -> bool:
    return bool(_GSTIN_RE.fullmatch(str(gstin or "").strip().upper()))


def _extract_gstin_prefix(folder_name: str) -> str:
    name = str(folder_name or "").strip().upper()
    if len(name) < _GSTIN_LEN:
        return ""
    token = name[:_GSTIN_LEN]
    if not token[:2].isdigit():
        return ""
    if not token[2:7].isalpha():
        return ""
    if not token[7:11].isdigit():
        return ""
    if not token[11].isalpha():
        return ""
    if not token[12].isalnum():
        return ""
    if token[13] != "Z":
        return ""
    if not token[14].isalnum():
        return ""
    return token


def _list_candidate_client_folders(base_dir: Path) -> List[str]:
    base_dir = Path(base_dir)
    if not base_dir.exists():
        return []

    blocked = {"backup", "database", "others", "raw_returns"}
    names: List[str] = []
    for child in base_dir.iterdir():
        if not child.is_dir():
            continue
        if child.name.startswith("."):
            continue
        if child.name.lower() in blocked:
            continue
        if _extract_gstin_prefix(child.name):
            names.append(child.name)
    return sorted(names)


def resolve_existing_folder_for_gstin(base_dir: Path, gstin: str) -> Optional[str]:
    """Return an existing client folder that matches GSTIN, ignoring suffix/trade name."""
    target = str(gstin or "").strip().upper()
    if len(target) != _GSTIN_LEN:
        return None

    candidates = [name for name in _list_candidate_client_folders(base_dir) if _extract_gstin_prefix(name) == target]
    if not candidates:
        return None

    for name in candidates:
        if name.upper() == target:
            return name

    # Stable canonical selection to avoid random folder switching.
    return sorted(candidates, key=lambda value: (len(value), value.upper()))[0]


def build_folder_map_by_gstin(base_dir: Path) -> Dict[str, str]:
    """Build canonical GSTIN -> folder map using suffix-insensitive GSTIN matching."""
    by_gstin: Dict[str, List[str]] = {}
    for folder in _list_candidate_client_folders(base_dir):
        gstin = _extract_gstin_prefix(folder)
        if not gstin:
            continue
        by_gstin.setdefault(gstin, []).append(folder)

    canonical: Dict[str, str] = {}
    for gstin, folders in by_gstin.items():
        exact = next((name for name in folders if name.upper() == gstin), None)
        if exact:
            canonical[gstin] = exact
            continue
        canonical[gstin] = sorted(folders, key=lambda value: (len(value), value.upper()))[0]
    return canonical


def choose_folder_name_for_client(base_dir: Path, gstin: str, trade_name: str) -> str:
    """Pick existing folder by GSTIN if present; otherwise create GSTIN[_TradeName]."""
    target_gstin = str(gstin or "").strip().upper()
    existing = resolve_existing_folder_for_gstin(base_dir, target_gstin)
    if existing:
        return existing

    clean_trade = sanitize_trade_name(str(trade_name or "").strip())
    return f"{target_gstin}_{clean_trade}" if clean_trade else target_gstin


def ensure_client_folder_for_gstin(base_dir: Path, gstin: str, trade_name: str = "") -> str:
    """Create or reuse the canonical client folder for a valid GSTIN."""
    target_gstin = str(gstin or "").strip().upper()
    if not is_valid_gstin(target_gstin):
        return ""
    folder_name = choose_folder_name_for_client(base_dir, target_gstin, trade_name)
    if not folder_name:
        return ""
    (Path(base_dir) / folder_name).mkdir(parents=True, exist_ok=True)
    return folder_name
