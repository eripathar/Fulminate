"""Scan nested download folders to detect file availability per period."""

from __future__ import annotations

import os
import re
from pathlib import Path

from loguru import logger

from Application.constants import ALL_FORMAT_KEYS, RETURN_FORMATS
from Application.path_layout import raw_returns_dir, raw_returns_fy_dir
from Application.processing.clients.folders import extract_gstin_from_folder

from .gstr2b_files import is_complete_gstr2b_json_set
from .periods import extract_period_from_name, get_fy_periods

_FY_RE = re.compile(r"^\d{4}-\d{2}$")


def _client_dir(base_dir: Path, gstin_folder: str) -> Path:
    """Return the client root directory for a GSTIN folder."""
    return Path(base_dir) / str(gstin_folder)


def _fy_scan_roots(base_dir: Path, gstin_folder: str) -> list[Path]:
    """Return FY container roots for both supported download layouts."""
    roots: list[Path] = []
    for candidate in (raw_returns_dir(base_dir, gstin_folder), _client_dir(base_dir, gstin_folder)):
        if candidate not in roots:
            roots.append(candidate)
    return roots


def _return_type_scan_dirs(base_dir: Path, gstin_folder: str, fy: str, return_type: str) -> list[Path]:
    """Return return-type directories for both supported download layouts."""
    folders: list[Path] = []
    for candidate in (
        raw_returns_fy_dir(base_dir, gstin_folder, fy) / return_type,
        _client_dir(base_dir, gstin_folder) / str(fy) / str(return_type),
    ):
        if candidate not in folders:
            folders.append(candidate)
    return folders


def detect_gstin_folders(base_dir) -> list[str]:
    """Scan base_dir for subdirectories matching GSTIN or GSTIN_TradeName."""
    base = Path(base_dir).expanduser().resolve()
    if not base.exists():
        return []

    blocked = {"backup", "database", "others", "raw_returns"}
    folders_by_gstin: dict[str, list[str]] = {}
    warned_invalid: set[str] = set()
    with os.scandir(base) as entries:
        for entry in entries:
            if not entry.is_dir():
                continue
            name = entry.name
            if name.startswith("."):
                continue
            if name.lower() in blocked:
                continue
            gstin = extract_gstin_from_folder(name)
            if gstin:
                folders_by_gstin.setdefault(gstin, []).append(name)
            elif "_" in name and name not in warned_invalid:
                warned_invalid.add(name)
                logger.warning(f"Ignoring invalid GSTIN folder: {name}")

    folders: list[str] = []
    for gstin, candidates in folders_by_gstin.items():
        exact = next((name for name in candidates if name.upper() == gstin), None)
        folders.append(exact or sorted(candidates, key=lambda value: (len(value), value.upper()))[0])
    return sorted(folders)


def detect_fy_folders(base_dir, gstin: str) -> list[str]:
    """Scan for FY folders under a GSTIN directory."""
    base = Path(base_dir).expanduser().resolve()
    from Application.downloads.index.source_locations import monthly_import_fys
    fys: list[str] = sorted(monthly_import_fys(base, gstin))
    for fy_dir in _fy_scan_roots(base, gstin):
        if not fy_dir.exists():
            continue
        with os.scandir(fy_dir) as entries:
            for entry in entries:
                if entry.is_dir() and _FY_RE.match(entry.name):
                    fys.append(entry.name)
    return sorted(set(fys))


def scan_fy_downloads(base_dir, gstin: str, fy: str) -> dict:
    """Scan downloads/{gstin}/{fy}/{GSTR1,GSTR2B,GSTR3B}/ folders."""
    fy_periods = get_fy_periods(fy)
    result = {period: {key: False for key in ALL_FORMAT_KEYS} for period in fy_periods}
    base = Path(base_dir).expanduser().resolve()
    gstr2b_candidates: dict[str, list[Path]] = {}
    gstr1_candidates: dict[str, list[Path]] = {}

    for return_type, ext_map in RETURN_FORMATS.items():
        for folder in _return_type_scan_dirs(base, gstin, fy, return_type):
            if not folder.exists():
                continue

            if return_type == "GSTR2B":
                for candidate in folder.rglob("*.json"):
                    if not candidate.is_file():
                        continue
                    if any(part.startswith(".staging_") for part in candidate.parts):
                        continue
                    period = extract_period_from_name(candidate.name)
                    if period and period in result:
                        gstr2b_candidates.setdefault(period, []).append(candidate)
                continue

            with os.scandir(folder) as entries:
                for entry in entries:
                    if not entry.is_file():
                        continue

                    ext = os.path.splitext(entry.name)[1].lower()
                    format_key = ext_map.get(ext)
                    if not format_key:
                        continue

                    if return_type == "GSTR3B" and ext == ".pdf":
                        lowered = entry.name.lower()
                        if "sys" in lowered or "system" in lowered:
                            hint = re.sub(r"[^a-z0-9]", "", lowered)
                        else:
                            hint = ""
                        format_key = "GSTR3B_sysgen_pdf" if hint and any(
                            token in hint for token in ("systemgenerated", "sysgen")
                        ) else "GSTR3B_pdf"

                    period = extract_period_from_name(entry.name)
                    if period and period in result:
                        if return_type == 'GSTR1' and format_key == 'GSTR1_zip':
                            gstr1_candidates.setdefault(period, []).append(Path(entry.path))
                        else:
                            result[period][format_key] = True

    for period, candidates in gstr2b_candidates.items():
        if is_complete_gstr2b_json_set(candidates, expected_period=period):
            result[period]["GSTR2B_json"] = True

    from Application.processing.source_files.gstr1_sets import preferred_set
    for period, candidates in gstr1_candidates.items():
        result[period]['GSTR1_zip'] = bool(preferred_set(candidates))
    return result
