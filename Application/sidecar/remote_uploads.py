"""Per-run private input slots with bounded receipt and commit reconciliation."""
from __future__ import annotations

import hashlib
import asyncio
import os
import shutil
from Application.storage_cleanup import remove_tree
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import AsyncIterable, Callable, Mapping, Sequence
from uuid import uuid4

from Application.sidecar.remote_context import OperationContext
from Application.sidecar.remote_files import TRANSFER_CHUNK_BYTES, private_path, safe_filename, stream_hash
from Application.sidecar.remote_permissions import TransferError, TransferPermissions

REVIEW_SECONDS = 10 * 60
_TERMINAL = {"committed", "failed", "cancelled"}


class UploadSizeExceeded(TransferError):
    pass


@dataclass(frozen=True)
class WorkflowUploadPolicy:
    workflow: str
    staging_root: Path
    extensions: frozenset[str]
    max_files: int | None = None
    max_file_bytes: int | None = None
    max_total_bytes: int | None = None


@dataclass(frozen=True)
class InputDeclaration:
    filename: str
    byte_size: int
    sha256: str = ""


@dataclass
class InputSlot:
    slot_id: str
    declaration: InputDeclaration
    path: Path
    state: str = "authorized"
    sha256: str = ""


@dataclass
class _Upload:
    upload_id: str
    context: OperationContext
    policy: WorkflowUploadPolicy
    directory: Path
    slots: dict[str, InputSlot]
    created: float
    state: str = "authorized"
    selection: object = None
    selection_recorded: bool = False
    result: dict[str, object] | None = None
    readers: int = 0


class UploadStore:
    def __init__(self, permissions: TransferPermissions, *, clock: Callable[[], float] = time.time) -> None:
        self.permissions = permissions
        self._clock = clock
        self._uploads: dict[str, _Upload] = {}
        self._lock = RLock()

    def authorize(self, context: OperationContext, policy: WorkflowUploadPolicy,
                  files: Sequence[InputDeclaration]) -> dict[str, object]:
        if not files or (policy.max_files is not None and len(files) > policy.max_files):
            raise TransferError("Select files within the workflow's existing limit.")
        total = 0
        for item in files:
            safe_filename(item.filename)
            if (item.byte_size <= 0 or Path(item.filename).suffix.lower() not in policy.extensions
                    or (policy.max_file_bytes is not None and item.byte_size > policy.max_file_bytes)
                    or (item.sha256 and (len(item.sha256) != 64
                        or any(char not in "0123456789abcdef" for char in item.sha256)))):
                raise TransferError("A selected file does not meet this workflow's input requirements.")
            total += item.byte_size
        if policy.max_total_bytes is not None and total > policy.max_total_bytes:
            raise TransferError("Selected files exceed the workflow's existing batch limit.")
        root = policy.staging_root
        from Application.business_workflows.private_destinations import checked_destination
        checked_destination(root.parent, root)
        root.mkdir(parents=True, exist_ok=True)
        upload_id = uuid4().hex
        directory = root / upload_id
        private_path(root, directory, must_exist=False)
        directory.mkdir()
        slots: dict[str, InputSlot] = {}
        used_names: set[str] = set()
        for item in files:
            slot_id = uuid4().hex
            filename = item.filename
            suffix = Path(filename).suffix
            stem = Path(filename).stem
            counter = 1
            while filename.casefold() in used_names:
                filename = f"{stem}_{counter:03d}{suffix}"
                counter += 1
            used_names.add(filename.casefold())
            slots[slot_id] = InputSlot(slot_id, item, directory / filename)
        upload = _Upload(upload_id, context, policy, directory, slots, self._clock())
        with self._lock:
            self._uploads[upload_id] = upload
            return self._status(upload)

    def _owned(self, context: OperationContext, upload_id: str, workflow: str | None = None) -> _Upload:
        upload = self._uploads.get(upload_id)
        if (upload is None or upload.context.binding != context.binding
                or (workflow is not None and upload.policy.workflow != workflow)):
            raise TransferError("The selected upload is unavailable.")
        if not upload.readers and upload.state not in _TERMINAL | {"receiving", "committing"} and self._clock() - upload.created > REVIEW_SECONDS:
            self._finish(upload, "failed", {"error": "This upload review expired. Select the files again."})
        return upload

    def permission(self, context: OperationContext, upload_id: str, slot_id: str) -> str:
        with self._lock:
            upload = self._owned(context, upload_id)
            slot = upload.slots.get(slot_id)
            if upload.state in _TERMINAL | {"committing"} or slot is None or slot.state != "authorized":
                raise TransferError("This input slot is not ready to receive a file.")
            return self.permissions.issue(context, "upload", f"{upload_id}:{slot_id}",
                                          slot.declaration.byte_size, slot.declaration.sha256)

    async def receive(self, context: OperationContext, token: str, chunks: AsyncIterable[bytes],
                      *, declared_length: int | None = None) -> dict[str, object]:
        claim = self.permissions.verify(token, context, "upload")
        upload_id, separator, slot_id = claim.resource_id.partition(":")
        if not separator:
            raise TransferError("Invalid input slot permission.")
        with self._lock:
            upload = self._owned(context, upload_id)
            slot = upload.slots.get(slot_id)
            if (slot is None or slot.state != "authorized" or upload.state in _TERMINAL | {"committing"}
                    or claim.byte_size != slot.declaration.byte_size or claim.sha256 != slot.declaration.sha256):
                raise TransferError("This input slot is not ready to receive a file.")
            if declared_length is not None and declared_length > claim.byte_size:
                raise UploadSizeExceeded("The received file exceeds its declared size.")
            slot.state = "receiving"
            upload.state = "receiving"
        try:
            target = private_path(upload.policy.staging_root, slot.path, must_exist=False)
            count = 0
            digest = hashlib.sha256()
            with target.open("xb") as stream:
                async for chunk in chunks:
                    count += len(chunk)
                    if count > claim.byte_size:
                        raise UploadSizeExceeded("The received file exceeds its declared size.")
                    for offset in range(0, len(chunk), TRANSFER_CHUNK_BYTES):
                        piece = memoryview(chunk)[offset:offset + TRANSFER_CHUNK_BYTES]
                        from Application.sidecar.operation_tasks import await_thread
                        await await_thread(stream.write, piece)
                        digest.update(piece)
            if count != claim.byte_size or (claim.sha256 and digest.hexdigest() != claim.sha256):
                raise TransferError("The received file does not match its declared size or hash.")
            private_path(upload.policy.staging_root, target)
            with self._lock:
                if upload.state in _TERMINAL:
                    slot.state = "failed"
                    self._cleanup(upload)
                    raise TransferError("This upload is no longer available.")
                slot.sha256 = digest.hexdigest()
                slot.state = "received"
                upload.state = ("review_ready" if all(item.state == "received" for item in upload.slots.values())
                                else "receiving" if any(item.state == "receiving" for item in upload.slots.values())
                                else "authorized")
                if upload.state == "review_ready":
                    upload.created = self._clock()
                return self._status(upload)
        except BaseException:
            with self._lock:
                slot.state = "failed"
                self._finish(upload, "failed", {"error": "File receipt failed. Select the files again."})
            raise

    def inputs(self, context: OperationContext, upload_id: str, workflow: str) -> dict[str, Path]:
        with self._lock:
            upload = self._owned(context, upload_id, workflow)
            if upload.state != "review_ready":
                raise TransferError("This upload is not ready for review.")
            slots = tuple(upload.slots.items())
        return self._verified_inputs(upload, slots)

    def _verified_inputs(self, upload, slots):
        paths = {}
        for key, slot in slots:
                path = private_path(upload.policy.staging_root, slot.path)
                with path.open("rb") as stream:
                    before = os.fstat(stream.fileno())
                    digest = stream_hash(stream)
                    after = os.fstat(stream.fileno())
                    if (before.st_size != slot.declaration.byte_size or digest != slot.sha256
                            or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
                        raise TransferError("An uploaded file changed. Select the files again.")
                private_path(upload.policy.staging_root, path)
                paths[key] = path
        return paths

    def read(self, context, upload_id, workflow, operation):
        with self._lock:
            upload = self._owned(context, upload_id, workflow)
            upload.readers += 1
        try:
            return operation(self.inputs(context, upload_id, workflow))
        finally:
            with self._lock:
                upload.readers -= 1
                if upload.state in _TERMINAL:
                    self._cleanup(upload)

    def expire(self):
        with self._lock:
            expired = [upload for upload in self._uploads.values()
                       if upload.state not in _TERMINAL | {"receiving", "committing"}
                       and not upload.readers and self._clock() - upload.created > REVIEW_SECONDS]
            for upload in expired:
                self._finish(upload, "failed", {"error": "This upload review expired. Select the files again."})

    def execute(self, context: OperationContext, upload_id: str, workflow: str, selection: object,
                operation: Callable[[Mapping[str, Path]], dict[str, object]]) -> dict[str, object]:
        with self._lock:
            upload = self._owned(context, upload_id, workflow)
            if upload.state in {"committed", "failed"} and upload.selection_recorded:
                if upload.selection != selection:
                    raise TransferError("This upload already completed with a different selection.")
                return self._status(upload)
            if upload.state != "review_ready" or upload.readers:
                raise TransferError("The upload is active or unavailable. Refresh its status.")
            upload.selection = deepcopy(selection)
            upload.selection_recorded = True
            upload.state = "committing"
        try:
            paths = self._verified_inputs(upload, tuple(upload.slots.items()))
            result = operation(paths)
        except Exception:
            with self._lock:
                self._finish(upload, "failed", {"error": "The workflow failed. Review its status before trying again."})
            raise
        with self._lock:
            state = "failed" if result.get("index_error") or result.get("import_error") else "committed"
            self._finish(upload, state, result)
            return self._status(upload)

    def status(self, context: OperationContext, upload_id: str) -> dict[str, object]:
        with self._lock:
            return self._status(self._owned(context, upload_id))

    def cancel(self, context: OperationContext, upload_id: str) -> dict[str, object]:
        with self._lock:
            upload = self._owned(context, upload_id)
            if upload.state in {"receiving", "committing"} or upload.readers:
                raise TransferError("The upload is active. Reconcile its status before cancelling.")
            if upload.state not in _TERMINAL:
                self._finish(upload, "cancelled", None)
            return self._status(upload)

    def close(self) -> None:
        """Backend shutdown only: commits already underway finish through execute()."""
        with self._lock:
            for upload in self._uploads.values():
                if upload.state != "committing":
                    if upload.state not in _TERMINAL:
                        upload.state = "cancelled"
                    self._cleanup(upload)

    def _finish(self, upload: _Upload, state: str, result: dict[str, object] | None) -> None:
        upload.state = state
        upload.result = deepcopy(result)
        self._cleanup(upload)

    @staticmethod
    def _cleanup(upload: _Upload) -> None:
        if upload.readers or any(slot.state == "receiving" for slot in upload.slots.values()) or not upload.directory.exists():
            return
        directory = private_path(upload.policy.staging_root, upload.directory, directory=True)
        remove_tree(directory, boundary=upload.policy.staging_root)

    @staticmethod
    def _status(upload: _Upload) -> dict[str, object]:
        value: dict[str, object] = {"upload_id": upload.upload_id, "state": upload.state,
            "slots": [{"slot_id": slot.slot_id, "filename": slot.declaration.filename,
                       "byte_size": slot.declaration.byte_size, "state": slot.state,
                       "sha256": slot.sha256} for slot in upload.slots.values()]}
        if upload.result is not None:
            value["result"] = deepcopy(upload.result)
        return value
