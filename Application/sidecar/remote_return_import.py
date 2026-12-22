"""Private-input adapter around the existing reviewed return-import workflow."""
from __future__ import annotations

from Application.storage_paths import processing_temp

from pathlib import Path

from Application.downloads.index.register_saved_files import (
    INDEX_FAILURE_CODE, INDEX_FAILURE_MESSAGE, delete_event_paths, register_saved_files,
)
from Application.sidecar.remote_files import private_path


def review_inputs(root: Path, folder: str, paths: dict, arguments: dict):
    from Application.business_workflows.manual_return_review import review_return_import
    directory = next(iter(paths.values())).parent
    return review_return_import(base_dir=root, gstin_folder=folder, source_dir=directory,
                                missing=arguments["missing"], return_type=arguments["return_type"])


def project_review(review, upload_id: str) -> dict:
    items = []
    for item in review.items:
        # Parser exception reasons may embed local paths. Fixed status descriptions
        # keep errors private while business classifications and choices stay intact.
        reason = {"already_imported": "An existing file has the same content.",
                  "valid": "Ready to import."}.get(
                      item.status, "This file does not match the selected return requirements.")
        fields = ("item_id", "source_names", "source_sha256", "label", "return_type",
                  "file_format", "gstin", "period", "period_label", "destination_name",
                  "status", "requested_missing", "selectable", "selected_by_default",
                  "conflict_kind", "existing_sha256")
        value = {key: getattr(item, key) for key in fields}
        value["reason"] = reason
        value["source_details"] = [{key: detail.get(key) for key in ("name", "size", "modified")}
                                   for detail in item.source_details]
        items.append(value)
    return {"upload_id": upload_id, "scanned_files": review.scanned_files,
            "items": items, "summary": review.to_dict()["summary"]}


def _remaining(matrix: dict, missing: dict[str, list[str]]) -> dict[str, list[str]]:
    from Application.business_workflows.manual_return_review import _MATRIX_KEYS
    available = {(row["period"], key) for fy in matrix.get("financial_years", [])
                 for row in fy["rows"] for key, cell in row["cells"].items()
                 if cell["state"] == "available"}
    return {label: absent for label, periods in missing.items()
            if (absent := [period for period in periods if (period, _MATRIX_KEYS.get(label)) not in available])}


def save_inputs(root: Path, folder: str, paths: dict, arguments: dict, selection: dict) -> dict:
    from Application.business_workflows.manual_return_import_v2 import execute_reviewed_return_import
    review = review_inputs(root, folder, paths, arguments)
    selected_ids = set(selection["selected_item_ids"])
    selected = [item for item in review.items if item.item_id in selected_ids]
    if selected_ids - {item.item_id for item in review.items}:
        raise ValueError("The review changed. Select files again.")
    for item in selected:
        if not item.selectable:
            continue
        destination = Path(item.destination_path)
        parent = destination.parent
        existing = parent
        while not existing.exists() and existing != root:
            existing = existing.parent
        if existing == root:
            private_path(root.parent, root, directory=True)
        else:
            private_path(root, existing, directory=True)
        if not destination.is_relative_to(root / folder):
            raise ValueError("Invalid return destination.")
        parent.mkdir(parents=True, exist_ok=True)
        targets = [destination]
        if item.return_type == "GSTR2B":
            targets = [parent / (Path(source).name if item.period in Path(source).name
                                  else f"{item.period}_GSTR2B_{index:03d}.json")
                       for index, source in enumerate(item.source_paths, start=1)]
        for target in [*targets, *(Path(path) for path in item.existing_paths or [])]:
            if not target.is_relative_to(root / folder):
                raise ValueError("Invalid return destination.")
            private_path(root, target, must_exist=target.exists())
    result = execute_reviewed_return_import(
        base_dir=root, gstin_folder=folder, source_dir=next(iter(paths.values())).parent,
        missing=arguments["missing"], selected_item_ids=selected_ids,
        conflict_action=selection["conflict_action"], return_type=arguments["return_type"],
    )
    index_error = ""
    preparation_states = []
    try:
        if result.imported_files and not result.saved_paths:
            raise ValueError("Saved file registration was unavailable.")
        register_saved_files(root, folder, [Path(path) for path in result.saved_paths], source="manual_import",
                             preparation_progress=preparation_states.append)
        delete_event_paths(root, [Path(path) for path in result.replaced_paths if not Path(path).exists()])
    except Exception:
        index_error = INDEX_FAILURE_CODE
    from Application.sidecar.downloads_runtime import get_downloads_runtime
    try:
        matrix = get_downloads_runtime(root).get_matrix_payload(gstin_folder=folder)
        remaining = _remaining(matrix, arguments["missing"])
    except Exception:
        index_error = INDEX_FAILURE_CODE
        remaining = arguments["missing"]
    skipped = result.skipped_files + sum(item.item_id not in selected_ids for item in review.items)
    messages = [f"Imported {result.imported_files} file(s); skipped {skipped}."]
    if index_error:
        messages.append(INDEX_FAILURE_MESSAGE)
    if result.import_error:
        messages.append("Some files could not be saved. Review the imported count before trying again.")
    if "cache_write_failed" in preparation_states:
        messages.append("The PDFs were saved. Use Rescan files to retry SysGen preparation.")
    return {"imported_files": result.imported_files, "skipped_files": skipped,
            "imported_by_label": result.imported_by_label, "messages": messages,
            "remaining_missing": remaining, "saved": True, "files_saved": bool(result.saved_paths),
            "index_error": index_error, "import_error": result.import_error,
            "selected_names": [name for item in selected for name in item.source_names], "input_ids": []}


def retain_inputs(root: Path, folder: str, paths: dict, arguments: dict, selection: dict,
                  services, context) -> dict:
    review = review_inputs(root, folder, paths, arguments)
    selected_ids = set(selection["selected_item_ids"])
    if selected_ids - {item.item_id for item in review.items}:
        raise ValueError("The selected files changed after review.")
    selected = [item for item in review.items if item.item_id in selected_ids and item.selectable]
    periods = [item.period for item in selected]
    if len(periods) != len(set(periods)):
        raise ValueError("Choose one source for each return period.")
    source_paths = [Path(path) for item in selected for path in item.source_paths]
    source_root = next(iter(paths.values())).parent
    entries = services.inputs.retain(context, "return-import", processing_temp("remote-retained-inputs"),
                                     source_paths, source_root=source_root) if source_paths else []
    remaining = {label: absent for label, values in arguments["missing"].items()
                 if (absent := [period for period in values if not any(
                     item.label == label and item.period == period for item in selected)])}
    return {"imported_files": len(source_paths), "skipped_files": len(review.items) - len(selected),
            "imported_by_label": {label: sum(item.label == label for item in selected)
                                  for label in {item.label for item in selected}},
            "messages": ["Using imported return files temporarily for this reconciliation."],
            "remaining_missing": remaining, "saved": False, "files_saved": False,
            "index_error": "", "import_error": "", "input_ids": [entry.input_id for entry in entries],
            "selected_names": [name for item in selected for name in item.source_names]}
