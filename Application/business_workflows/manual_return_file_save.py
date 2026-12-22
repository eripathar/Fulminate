"""Stage one reviewed return on its destination volume before atomic publication."""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import Callable
from uuid import uuid4

_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
PRIVATE_IMPORT_DIRECTORY = ".fulminate-import-staging"


def _check_path(boundary: Path, candidate: Path) -> Path:
    root = Path(os.path.abspath(boundary))
    target = Path(os.path.abspath(candidate))
    if target == root or not target.is_relative_to(root):
        raise ValueError("The return destination is outside the selected customer folder.")
    for path in (target, *target.parents):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE_POINT:
            raise ValueError("The return destination is unavailable. Check the customer folder.")
    if target.exists() and not target.is_file():
        raise ValueError("The return destination is unavailable. Check the customer folder.")
    return target


def save_return_file(destination: Path, writer: Callable[[Path], object], *, boundary: Path) -> None:
    """A failed writer leaves an existing final file intact; no batch transaction implied."""
    destination = _check_path(boundary, destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _check_path(boundary, destination)
    staging_root = destination.parent / PRIVATE_IMPORT_DIRECTORY
    # Validate directory ancestry through a prospective child, without treating
    # the staging directory as an ordinary final file.
    _check_path(boundary, staging_root / "probe")
    staging_root.mkdir(exist_ok=True)
    directory = staging_root / uuid4().hex
    _check_path(boundary, directory / "probe")
    directory.mkdir()
    temporary = directory / destination.name
    try:
        writer(temporary)
        temporary = _check_path(boundary, temporary)
        if not temporary.is_file():
            raise ValueError("The selected return could not be staged.")
        _check_path(boundary, destination)
        os.replace(temporary, destination)
    finally:
        # Only the UUID directory created above is cleaned. Final output and
        # workflow-owned archives are never removed by this helper.
        _check_path(boundary, directory / "probe")
        shutil.rmtree(directory)
