"""Owned direct inputs for existing processing operations."""
from __future__ import annotations

from Application.storage_paths import processing_temp

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from Application.sidecar.remote_context import OperationContext
from Application.sidecar.remote_files import private_path
from Application.sidecar.remote_permissions import TransferError
from Application.sidecar.remote_uploads import InputDeclaration, WorkflowUploadPolicy

ProcessingWorkflow = Literal["purchase_vs_2b", "sales_vs_gstr1", "random_reco",
                             "outward_vs_ewb_einv", "gstr3b_vs_2b", "gstr1_vs_3b", "gstr8a_vs_2b", "conso"]
BOOK_EXTENSIONS = frozenset({".xlsx", ".xls", ".csv"})
ANNUAL_8A_EXTENSIONS = frozenset({".xlsx", ".xls", ".zip"})
SOURCE_EXTENSIONS = frozenset({".xlsx", ".xls", ".csv", ".json", ".zip", ".pdf"})


class FileDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str
    byte_size: int
    sha256: str = ""


class InputAuthorizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    workflow: ProcessingWorkflow
    files: list[FileDeclaration]


class InputRetainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    workflow: ProcessingWorkflow


def authorize_inputs(services, context: OperationContext, root: Path,
                     payload: InputAuthorizeRequest) -> dict:
    from Application.processing.source_files.read_files import MAX_SOURCE_BYTES
    if payload.workflow == "gstr8a_vs_2b":
        for file in payload.files:
            suffix = Path(file.filename).suffix.lower()
            if suffix not in ANNUAL_8A_EXTENSIONS:
                raise TransferError("Select an .xlsx or ZIP file.")
    policy = WorkflowUploadPolicy(payload.workflow, root / ".fulminate-import-staging",
                                  ANNUAL_8A_EXTENSIONS if payload.workflow == "gstr8a_vs_2b" else SOURCE_EXTENSIONS,
                                  max_file_bytes=MAX_SOURCE_BYTES if payload.workflow in {"outward_vs_ewb_einv", "gstr8a_vs_2b"} else None)
    return services.uploads.authorize(context, policy,
                                     [InputDeclaration(**file.model_dump()) for file in payload.files])


def _input_sheet_names(path: Path, workflow: str) -> list[str]:
    from Application.processing.source_files.xlsx_workbook import XLSX_INPUT_SUFFIXES, xlsx_sheet_names

    if path.suffix.lower() in XLSX_INPUT_SUFFIXES and workflow in {
        "purchase_vs_2b", "sales_vs_gstr1", "random_reco", "gstr8a_vs_2b",
    }:
        return xlsx_sheet_names(path)
    return []


def retain_inputs(services, context: OperationContext, root: Path,
                  workflow: str, paths: dict[str, Path]) -> dict:
    sheets = [_input_sheet_names(path, workflow) for path in paths.values()]
    entries = services.inputs.retain(context, workflow,
                                    processing_temp("remote-retained-inputs"),
                                    list(paths.values()), source_root=next(iter(paths.values())).parent)
    return {"inputs": [
        {**entry.descriptor(), "file_name": entry.file.filename, "sheet_names": names}
        for entry, names in zip(entries, sheets)
    ]}


def resolve_input(services, context: OperationContext, input_id: str, workflow: str,
                  *, extensions: frozenset[str] = SOURCE_EXTENSIONS,
                  return_source: bool = False) -> Path:
    try:
        path = services.inputs.resolve(context, input_id, workflow)
    except TransferError:
        if not return_source:
            raise
        # Reviewed temporary return inputs have their own workflow binding.
        path = services.inputs.resolve(context, input_id, "return-import")
    if path.suffix.lower() not in extensions:
        raise TransferError("This input format is not supported for the selected source.")
    return path


def retain_saved_source(services, context: OperationContext, root: Path,
                        folder: str, workflow: str, path: Path) -> dict:
    source = private_path(root / folder, path)
    from threading import RLock
    from Application.sidecar.remote_files import stream_hash
    if not hasattr(services, "saved_input_lock"):
        services.saved_input_lock = RLock()
        services.saved_inputs = {}
    with services.saved_input_lock:
        info = source.stat()
        key = context.binding, workflow, str(source), info.st_size, info.st_mtime_ns, info.st_ctime_ns
        if key in services.saved_inputs:
            return services.saved_inputs[key]
        sheets = _input_sheet_names(source, workflow)
        entries = services.inputs.retain(context, workflow,
                                        processing_temp("remote-retained-inputs"),
                                        [source], source_root=root)
        entry = entries[0]
        services.saved_inputs[key] = {**entry.descriptor(), "file_name": entry.file.filename, "sheet_names": sheets}
        return services.saved_inputs[key]
