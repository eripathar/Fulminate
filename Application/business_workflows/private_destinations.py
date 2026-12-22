"""Validate download destinations before any directory or file is created."""
import os
import stat
from pathlib import Path


def checked_destination(root: Path, target: Path) -> Path:
    boundary = Path(os.path.abspath(root))
    candidate = Path(os.path.abspath(target))
    if candidate == boundary or not candidate.is_relative_to(boundary):
        raise ValueError("The destination is outside the Downloads location.")
    for part in (candidate, *candidate.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            raise ValueError("The destination contains a redirected folder.")
    return candidate
