"""Server-owned private files and current-run output handles; no path API."""
from __future__ import annotations

import hashlib
import os
import shutil
from Application.storage_cleanup import remove_tree
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from threading import RLock
from typing import BinaryIO, Iterator
from uuid import uuid4

from Application.business_records.output_records import OutputDescriptor
from Application.sidecar.remote_context import OperationContext
from Application.sidecar.remote_permissions import TransferError

TRANSFER_CHUNK_BYTES = 1024 * 1024
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                   *(f"LPT{i}" for i in range(1, 10))}


def safe_filename(value: str) -> str:
    if (not value or value in {".", ".."} or value[-1:] in {" ", "."}
            or any(ord(char) < 32 or char in '<>:"/\\|?*' for char in value)
            or PureWindowsPath(value).is_absolute()
            or value.split(".")[0].upper() in _RESERVED_NAMES):
        raise TransferError("Choose a file with a safe filename.")
    return value


def private_path(root: Path, path: Path, *, must_exist: bool = True, directory: bool = False) -> Path:
    """Check lexical containment before resolving, including every existing ancestor."""
    boundary = Path(os.path.abspath(root))
    candidate = Path(os.path.abspath(path))
    if candidate == boundary or not candidate.is_relative_to(boundary):
        raise TransferError("The selected file is unavailable.")
    for part in (candidate, *candidate.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if must_exist or part != candidate:
                raise TransferError("The selected file is unavailable.") from None
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE_POINT:
            raise TransferError("The selected file is unavailable.")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(boundary.resolve()):
        raise TransferError("The selected file is unavailable.")
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if must_exist and not expected(candidate.stat().st_mode):
        raise TransferError("The selected file is unavailable.")
    return candidate


def stream_hash(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    while chunk := stream.read(TRANSFER_CHUNK_BYTES):
        digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class PrivateFile:
    file_id: str
    binding: tuple[str, str, str | None]
    action_id: str
    root: Path
    path: Path
    filename: str
    media_type: str
    byte_size: int
    sha256: str

    def descriptor(self) -> dict[str, object]:
        return OutputDescriptor(file_id=self.file_id, filename=self.filename,
                                media_type=self.media_type, byte_size=self.byte_size).model_dump()


class PrivateOutputRegistry:
    def __init__(self) -> None:
        self._files: dict[str, PrivateFile] = {}
        self._managed: list[tuple[Path, Path]] = []
        self._lock = RLock()

    def publish(self, context: OperationContext, action_id: str, root: Path, path: Path,
                *, media_type: str = "application/octet-stream") -> PrivateFile:
        candidate = private_path(root, path)
        filename = safe_filename(candidate.name)
        with candidate.open("rb") as stream:
            before = os.fstat(stream.fileno())
            digest = stream_hash(stream)
            after = os.fstat(stream.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise TransferError("The selected file changed. Try again.")
        private_path(root, candidate)
        entry = PrivateFile(uuid4().hex, context.binding, action_id, root, candidate,
                            filename, media_type, after.st_size, digest)
        with self._lock:
            self._files[entry.file_id] = entry
        return entry

    def publish_bytes(self, context: OperationContext, action_id: str, managed_root: Path,
                      filename: str, content: bytes, *, media_type: str = "application/octet-stream") -> PrivateFile:
        filename = safe_filename(filename)
        from Application.business_workflows.private_destinations import checked_destination
        checked_destination(managed_root.parent, managed_root)
        managed_root.mkdir(parents=True, exist_ok=True)
        directory = managed_root / uuid4().hex
        private_path(managed_root, directory, must_exist=False)
        directory.mkdir()
        try:
            target = private_path(managed_root, directory / filename, must_exist=False)
            with target.open("xb") as stream:
                stream.write(content)
            entry = self.publish(context, action_id, managed_root, target, media_type=media_type)
        except BaseException:
            remove_tree(private_path(managed_root, directory, directory=True), boundary=managed_root)
            raise
        with self._lock:
            self._managed.append((managed_root, directory))
        return entry

    def close(self) -> None:
        """Backend shutdown: clear handles and delete only files created by publish_bytes."""
        with self._lock:
            managed = self._managed
            self._managed = []
            self._files.clear()
        for root, directory in managed:
            if directory.exists():
                remove_tree(private_path(root, directory, directory=True), boundary=root)

    def resolve(self, context: OperationContext, file_id: str) -> PrivateFile:
        with self._lock:
            entry = self._files.get(file_id)
        if entry is None or not context.owns(entry.binding):
            raise TransferError("The selected file is unavailable.")
        return entry

    @contextmanager
    def open_verified(self, context: OperationContext, file_id: str) -> Iterator[tuple[PrivateFile, BinaryIO]]:
        entry = self.resolve(context, file_id)
        candidate = private_path(entry.root, entry.path)
        with candidate.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != entry.byte_size:
                raise TransferError("The selected file is unavailable.")
            if stream_hash(stream) != entry.sha256:
                raise TransferError("The selected file changed. Refresh the result.")
            after = os.fstat(stream.fileno())
            if (info.st_size, info.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise TransferError("The selected file changed. Refresh the result.")
            private_path(entry.root, candidate)
            stream.seek(0)
            yield entry, stream
