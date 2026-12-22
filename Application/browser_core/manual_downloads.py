from __future__ import annotations

import re
import os
from pathlib import Path
import stat
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError
from typing import Optional

from Application.path_layout import others_dir

MANUAL_DOWNLOAD_DESTINATIONS = {
    "gstin_others",
    "system_downloads",
    "ask_save_as",
}
MANUAL_DOWNLOAD_DESTINATION_DEFAULT = "gstin_others"


def normalize_manual_download_destination(raw_value: str | None) -> str:
    value = str(raw_value or "").strip().lower()
    return value if value in MANUAL_DOWNLOAD_DESTINATIONS else MANUAL_DOWNLOAD_DESTINATION_DEFAULT


def system_download_dir() -> Path:
    return (Path.home() / "Downloads").expanduser().resolve()


# ═════════════════════════════════════════════════════════════════════════════
# MANUAL DOWNLOAD SAVE LOCATION (auto-save flow)
#
# Files downloaded manually from the GST portal (when no automation task is
# running) are auto-saved into this folder. Default: the OS Downloads folder
# (~/Downloads on Windows/macOS/Linux).
#
# POWER USER: To change the save location, set this to an absolute Path, e.g.
#     MANUAL_DOWNLOAD_SAVE_DIR = Path.home() / "Documents" / "GST"
# Leave as None to keep using the OS Downloads folder. The folder is created
# on demand — it does not need to exist when you set it.
#
# A restart of the sidecar is required after changing this constant.
# ═════════════════════════════════════════════════════════════════════════════
MANUAL_DOWNLOAD_SAVE_DIR: Optional[Path] = None


def resolve_auto_save_dir() -> Path:
    """Return the target directory for auto-saved manual portal downloads."""
    target = MANUAL_DOWNLOAD_SAVE_DIR if MANUAL_DOWNLOAD_SAVE_DIR is not None else system_download_dir()
    target = Path(target).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    return target.resolve()


# Windows reserves these characters in filenames; strip them to keep the save
# operation safe across OSes.
_FILENAME_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_FILENAME_MAX_STEM_LEN = 180

DIRECT_OPEN_REFUSED = "This file cannot be opened directly. Use Show in folder to review it."
_DIRECT_OPEN_SUFFIXES = frozenset({".pdf", ".xlsx", ".csv", ".json"})


def download_file_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def native_download_target(path: Path, saved_identity: tuple[int, int, int, int]) -> Path:
    """Validate the recorded canonical file immediately before opening it."""
    if not path.is_absolute() or any(":" in part or part.rstrip(" .") != part for part in path.parts[1:]):
        raise ValueError(DIRECT_OPEN_REFUSED)
    suffix = path.suffix.lower()
    if suffix not in _DIRECT_OPEN_SUFFIXES:
        raise ValueError(DIRECT_OPEN_REFUSED)
    try:
        target = path.resolve(strict=True)
        if target != path or target.suffix.lower() != suffix or not target.is_file():
            raise ValueError(DIRECT_OPEN_REFUSED)
        with target.open("rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or download_file_identity(info) != saved_identity:
                raise ValueError(DIRECT_OPEN_REFUSED)
            sample = file.read(4096)
            if suffix == ".pdf" and sample.startswith(b"%PDF-"):
                return target
            if suffix == ".xlsx" and sample.startswith(b"PK\x03\x04"):
                with ZipFile(file) as archive:
                    names = {name.casefold() for name in archive.namelist()}
                    if ("xl/workbook.xml" in names and not any("vbaproject" in name or name.startswith("xl/macrosheets/") for name in names)):
                        entry = archive.getinfo("[Content_Types].xml")
                        if entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
                            raise ValueError(DIRECT_OPEN_REFUSED)
                        with archive.open(entry) as manifest:
                            types = manifest.read(1024 * 1024 + 1).lower()
                        if (len(types) <= 1024 * 1024 and b"macroenabled" not in types
                                and b"spreadsheetml.sheet.main+xml" in types):
                            return target
            if suffix in {".csv", ".json"}:
                encoding = "utf-16" if sample.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
                text = sample.decode(encoding, errors="replace").lstrip()
                if not any(ord(char) < 32 and char not in "\r\n\t" for char in text):
                    if suffix == ".json" and text.startswith(("{", "[")):
                        return target
                    if suffix == ".csv" and text and not text.startswith(("<", "{", "[", "#!")) and ("," in text or "\t" in text):
                        return target
    except (OSError, RuntimeError, BadZipFile, KeyError, UnicodeError, EOFError, ZlibError):
        pass
    raise ValueError(DIRECT_OPEN_REFUSED)


def sanitize_filename(name: str) -> str:
    """Strip OS-invalid characters and trim overly long names."""
    raw = str(name or "").strip()
    if not raw:
        return "download"
    cleaned = _FILENAME_INVALID_CHARS.sub("_", raw).strip(" .")
    if not cleaned:
        return "download"
    stem = Path(cleaned).stem
    suffix = Path(cleaned).suffix
    if len(stem) > _FILENAME_MAX_STEM_LEN:
        stem = stem[:_FILENAME_MAX_STEM_LEN]
    return f"{stem}{suffix}" if suffix else stem


def find_unique_save_path(
    directory: Path,
    filename: str,
    reserved_names: Optional[set[str]] = None,
) -> Path:
    """Resolve a non-colliding target path using Chrome-style ``name (1).ext``.

    Checks both the filesystem AND ``reserved_names`` (in-flight saves) so two
    concurrent saves of the same suggested filename do not collide.
    """
    directory = Path(directory)
    safe = sanitize_filename(filename)
    stem = Path(safe).stem or "download"
    suffix = Path(safe).suffix
    reserved = reserved_names or set()

    candidate = f"{stem}{suffix}"
    counter = 1
    while (directory / candidate).exists() or candidate in reserved:
        candidate = f"{stem} ({counter}){suffix}"
        counter += 1
    return directory / candidate


def resolve_manual_download_target(
    *,
    base_download_dir: Path,
    destination: str,
    gstin_folder: Optional[str] = None,
    gstin: Optional[str] = None,
) -> Optional[Path]:
    normalized = normalize_manual_download_destination(destination)
    if normalized == "ask_save_as":
        return None
    if normalized == "system_downloads":
        target = system_download_dir()
        target.mkdir(parents=True, exist_ok=True)
        return target

    folder = str(gstin_folder or gstin or "").strip()
    if folder:
        target = others_dir(base_download_dir, folder)
        target.mkdir(parents=True, exist_ok=True)
        return target

    target = system_download_dir()
    target.mkdir(parents=True, exist_ok=True)
    return target
