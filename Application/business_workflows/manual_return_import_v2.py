from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from Application.business_workflows.manual_return_review import (
    review_return_import,
)
from Application.business_workflows.manual_return_file_save import save_return_file
from Application.business_workflows.manual_return_review_models import ReturnImportReview
from Application.processing.parsers.sysgen_preparation import PREPARATION
from Application.processing.parsers.sysgen_record import SourceSnapshot
from Application.downloads.redownload import (
    SelectedDownloadCell,
    SelectedExistingFile,
    archive_existing_files_for_overwrite,
    restore_archived_files,
    selection_key,
)

PARTIAL_IMPORT_FAILURE_CODE = "IMPORT_FAILED_AFTER_PARTIAL_SAVE"


@dataclass(frozen=True)
class ReturnImportExecutionResult:
    imported_files: int
    skipped_files: int
    imported_by_label: dict[str, int]
    messages: list[str]
    saved_paths: list[str] = field(default_factory=list)
    replaced_paths: list[str] = field(default_factory=list)
    import_error: str = ""

    def to_dict(self) -> dict:
        return {
            "imported_files": self.imported_files,
            "skipped_files": self.skipped_files,
            "imported_by_label": dict(self.imported_by_label),
            "messages": list(self.messages),
            "saved_paths": list(self.saved_paths),
            "import_error": self.import_error,
        }


def execute_reviewed_return_import(
    *,
    base_dir: Path,
    gstin_folder: str,
    source_dir: Path,
    missing: dict[str, Iterable[str]],
    selected_item_ids: set[str],
    conflict_action: str,
    return_type: str = "",
    reviewed: ReturnImportReview | None = None,
) -> ReturnImportExecutionResult:
    action = str(conflict_action or "skip").strip().lower()
    if action not in {"skip", "replace"}:
        raise ValueError("Conflict action must be skip or replace")

    review = reviewed if reviewed is not None else review_return_import(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        source_dir=source_dir,
        missing=missing,
        return_type=return_type,
    )
    current_by_id = {item.item_id: item for item in review.items}
    missing_ids = selected_item_ids - set(current_by_id)
    if missing_ids:
        raise ValueError("Selected folder contents changed after preview; review the folder again")

    imported = 0
    skipped = 0
    by_label: dict[str, int] = {}
    messages: list[str] = []
    saved_paths: list[str] = []
    replaced_paths: list[str] = []
    import_error = ""
    for item in review.items:
        if item.item_id not in selected_item_ids:
            continue
        if not item.selectable:
            skipped += 1
            continue
        if item.conflict_kind == "different_existing" and action == "skip":
            skipped += 1
            messages.append(f"Skipped existing {item.label} for {item.period_label}")
            continue

        destination = Path(item.destination_path)
        archived = []
        written: list[Path] = []
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if item.conflict_kind in {"different_existing", "corrupt_existing"}:
                column_key = "GSTR1_zip" if item.return_type == "GSTR1" else "GSTR2B_json" if item.return_type == "GSTR2B" else item.label
                archived = archive_existing_files_for_overwrite(
                    client_root=Path(base_dir) / gstin_folder,
                    selected_items=[SelectedDownloadCell(
                        period=item.period,
                        column_key=column_key,
                        state="available",
                        existing_files=tuple(SelectedExistingFile(path) for path in item.existing_paths or []),
                    )],
                    downloaded_keys={selection_key(item.period, column_key)},
                )
            if item.return_type == "GSTR2B":
                destination.parent.mkdir(parents=True, exist_ok=True)
                for index, raw_source in enumerate(item.source_paths, start=1):
                    source = Path(raw_source)
                    name = source.name if item.period in source.name else f"{item.period}_GSTR2B_{index:03d}.json"
                    written_path = destination.parent / name
                    written.append(written_path)
                    save_return_file(written_path, lambda staged: shutil.copy2(source, staged),
                                     boundary=Path(base_dir) / gstin_folder)
            elif item.generated_payload and item.generated_payload.get("kind") == "json":
                written.append(destination)
                save_return_file(destination, lambda staged: staged.write_text(
                    json.dumps(item.generated_payload["content"], ensure_ascii=True, indent=2), encoding="utf-8"),
                    boundary=Path(base_dir) / gstin_folder)
            elif item.sysgen_facts is not None:
                snapshot = SourceSnapshot.read(Path(item.source_paths[0]))
                if snapshot.sha256 != item.source_sha256:
                    raise ValueError("The SysGen PDF changed after review.")
                written.append(destination)
                save_return_file(destination, lambda staged: staged.write_bytes(snapshot.content),
                                 boundary=Path(base_dir) / gstin_folder)
            else:
                written.append(destination)
                save_return_file(destination, lambda staged: shutil.copy2(item.source_paths[0], staged),
                                 boundary=Path(base_dir) / gstin_folder)
        except Exception:
            for path in written:
                path.unlink(missing_ok=True)
            restore_archived_files(archived)
            if not imported:
                raise ValueError("The selected return could not be saved. Check folder access and disk space, then review the files again.") from None
            import_error = PARTIAL_IMPORT_FAILURE_CODE
            messages.append(f"Saved {imported} item(s). One item failed; remaining items were not attempted. Review the files again before continuing.")
            break
        try:
            os.utime(destination, None)
        except Exception:
            pass
        if item.sysgen_facts is not None:
            try:
                PREPARATION.store.publish(destination, snapshot, item.sysgen_facts)
            except (OSError, ValueError):
                messages.append(f"Saved {item.label} for {item.period_label}. Use Rescan files to retry PDF preparation.")
        imported += 1
        saved_paths.extend(str(path) for path in written)
        replaced_paths.extend(str(entry.original) for entry in archived)
        by_label[item.label] = by_label.get(item.label, 0) + 1

    return ReturnImportExecutionResult(
        imported_files=imported,
        skipped_files=skipped,
        imported_by_label=by_label,
        messages=messages,
        saved_paths=saved_paths,
        replaced_paths=replaced_paths,
        import_error=import_error,
    )
