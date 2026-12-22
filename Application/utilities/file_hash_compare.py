"""GUI-independent streaming file hash comparison service."""

from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

HashAlgorithm = Literal["sha256", "sha512", "sha1", "md5"]
CHUNK_SIZE_BYTES = 10 * 1024 * 1024
SUPPORTED_ALGORITHMS: tuple[HashAlgorithm, ...] = ("sha256", "sha512", "sha1", "md5")


def _stat_identity(value: os.stat_result) -> tuple[int, ...]:
    # Windows path/handle stat can disagree on ctime (creation vs change time).
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns


def file_identity(path: Path) -> tuple[int, ...]:
    return _stat_identity(path.stat())


class HashComparisonCancelled(Exception):
    """Raised when a comparison is cancelled between read chunks."""


@dataclass(frozen=True)
class HashComparisonResult:
    file1_hash: str
    file2_hash: str
    equal: bool
    same_file: bool


def validate_hash_algorithm(algorithm: str) -> HashAlgorithm:
    normalized = str(algorithm or "").strip().lower()
    if normalized not in SUPPORTED_ALGORITHMS:
        raise ValueError("Unsupported hash algorithm.")
    return normalized  # type: ignore[return-value]


def validate_file(path: Path) -> Path:
    raw_path = path.expanduser()
    if raw_path.is_symlink():
        raise ValueError(f"Symbolic links are not supported: {raw_path.name}")
    try:
        resolved = raw_path.resolve(strict=True)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"File not found: {raw_path.name}") from exc
    except OSError as exc:
        raise OSError(f"Could not access {raw_path.name}.") from exc
    if not resolved.is_file():
        raise ValueError(f"The selected path is not a regular file: {resolved.name}")
    return resolved


def paths_refer_to_same_file(file1: Path, file2: Path) -> bool:
    try:
        return os.path.samefile(file1, file2)
    except OSError:
        return os.path.normcase(str(file1)) == os.path.normcase(str(file2))


def calculate_file_hash(
    file_path: Path,
    algorithm: str,
    *,
    cancel_event: threading.Event | None = None,
    on_progress: Callable[[int], None] | None = None,
    expected_identity: tuple[int, ...] | None = None,
) -> str:
    """Return a lowercase digest while reading exactly 10 MB chunks."""
    hash_object = hashlib.new(validate_hash_algorithm(algorithm))
    try:
        with file_path.open("rb") as source_file:
            if expected_identity is not None and _stat_identity(os.fstat(source_file.fileno())) != expected_identity:
                raise ValueError("Files changed during comparison. Compare again.")
            while chunk := source_file.read(CHUNK_SIZE_BYTES):
                if cancel_event is not None and cancel_event.is_set():
                    raise HashComparisonCancelled
                hash_object.update(chunk)
                if on_progress is not None:
                    on_progress(len(chunk))
            if expected_identity is not None and (
                _stat_identity(os.fstat(source_file.fileno())) != expected_identity
                or file_identity(file_path) != expected_identity
            ):
                raise ValueError("Files changed during comparison. Compare again.")
    except PermissionError as exc:
        raise PermissionError(f"Permission denied while reading {file_path.name}.") from exc
    except OSError as exc:
        raise OSError(f"Could not read {file_path.name}.") from exc
    return hash_object.hexdigest()


def compare_files(
    file1: Path,
    file2: Path,
    algorithm: str,
    *,
    cancel_event: threading.Event | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> HashComparisonResult:
    first = validate_file(file1)
    second = validate_file(file2)
    same_file = paths_refer_to_same_file(first, second)
    first_hash = calculate_file_hash(first, algorithm, cancel_event=cancel_event, on_progress=on_progress)
    second_hash = calculate_file_hash(second, algorithm, cancel_event=cancel_event, on_progress=on_progress)
    return HashComparisonResult(
        file1_hash=first_hash,
        file2_hash=second_hash,
        equal=first_hash == second_hash,
        same_file=same_file,
    )
