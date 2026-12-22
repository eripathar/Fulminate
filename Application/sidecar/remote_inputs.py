"""Retained temporary workflow inputs, isolated from upload staging and outputs."""
from __future__ import annotations

import shutil
from Application.storage_cleanup import remove_tree
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Sequence
from uuid import uuid4

from Application.sidecar.remote_context import OperationContext
from Application.sidecar.remote_files import (
    TRANSFER_CHUNK_BYTES, PrivateFile, PrivateOutputRegistry, private_path, safe_filename, stream_hash,
)
from Application.sidecar.remote_permissions import TransferError


@dataclass(frozen=True)
class PrivateInput:
    input_id: str
    workflow: str
    file: PrivateFile

    def descriptor(self) -> dict[str, object]:
        return {"input_id": self.input_id, "filename": self.file.filename,
                "byte_size": self.file.byte_size, "sha256": self.file.sha256}


class PrivateInputRegistry:
    def __init__(self) -> None:
        self._files = PrivateOutputRegistry()
        self._inputs: dict[str, PrivateInput] = {}
        self._managed: list[tuple[Path, Path]] = []
        self._lock = RLock()

    def retain(self, context: OperationContext, workflow: str, managed_root: Path,
               paths: Sequence[Path], *, source_root: Path) -> list[PrivateInput]:
        """Only a trusted workflow adapter supplies selected, validated source paths."""
        if not workflow or not paths:
            raise TransferError("Select temporary inputs for an existing workflow.")
        from Application.business_workflows.private_destinations import checked_destination
        checked_destination(managed_root.parent, managed_root)
        managed_root.mkdir(parents=True, exist_ok=True)
        directory = managed_root / uuid4().hex
        private_path(managed_root, directory, must_exist=False)
        directory.mkdir()
        retained: list[PrivateInput] = []
        used_names: set[str] = set()
        try:
            for source in paths:
                source = private_path(source_root, source)
                filename = safe_filename(source.name)
                stem, suffix = Path(filename).stem, Path(filename).suffix
                index = 1
                while filename.casefold() in used_names:
                    filename = f"{stem}_{index:03d}{suffix}"
                    index += 1
                used_names.add(filename.casefold())
                target = private_path(managed_root, directory / filename, must_exist=False)
                with source.open("rb") as source_stream, target.open("xb") as target_stream:
                    before = os.fstat(source_stream.fileno())
                    original_hash = stream_hash(source_stream)
                    source_stream.seek(0)
                    shutil.copyfileobj(source_stream, target_stream, length=TRANSFER_CHUNK_BYTES)
                    after = os.fstat(source_stream.fileno())
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise TransferError("A selected temporary input changed. Select the files again.")
                file = self._files.publish(context, workflow, managed_root, target)
                if file.sha256 != original_hash:
                    raise TransferError("A selected temporary input changed. Select the files again.")
                retained.append(PrivateInput(uuid4().hex, workflow, file))
        except BaseException:
            remove_tree(private_path(managed_root, directory, directory=True), boundary=managed_root)
            raise
        with self._lock:
            self._managed.append((managed_root, directory))
            for item in retained:
                self._inputs[item.input_id] = item
        return retained

    def resolve(self, context: OperationContext, input_id: str, workflow: str) -> Path:
        with self._lock:
            item = self._inputs.get(input_id)
        if item is None or item.workflow != workflow:
            raise TransferError("The selected temporary input is unavailable for this workflow.")
        with self._files.open_verified(context, item.file.file_id):
            return item.file.path

    @contextmanager
    def open_verified(self, context: OperationContext, input_id: str, workflow: str):
        with self._lock:
            item = self._inputs.get(input_id)
        if item is None or item.workflow != workflow:
            raise TransferError("The selected temporary input is unavailable for this workflow.")
        with self._files.open_verified(context, item.file.file_id) as opened:
            yield opened

    def release(self, context: OperationContext, input_id: str, workflow: str) -> None:
        with self._lock:
            item = self._inputs.get(input_id)
            if item is None or item.workflow != workflow:
                raise TransferError("The selected temporary input is unavailable for this workflow.")
            with self._files.open_verified(context, item.file.file_id):
                pass
            path = private_path(item.file.root, item.file.path)
            path.unlink()
            self._inputs.pop(input_id, None)
            try:
                path.parent.rmdir()
            except OSError:
                pass

    def close(self) -> None:
        with self._lock:
            managed = self._managed
            self._managed = []
            self._inputs.clear()
        self._files.close()
        for root, directory in managed:
            if directory.exists():
                remove_tree(private_path(root, directory, directory=True), boundary=root)
