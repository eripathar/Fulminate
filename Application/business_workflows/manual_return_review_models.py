from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, fields
from typing import Any
from Application.processing.parsers.sysgen_record import SysGenFacts


@dataclass(frozen=True)
class ReturnImportItem:
    item_id: str
    source_names: list[str]
    source_details: list[dict[str, Any]]
    source_paths: list[str]
    source_sha256: str
    label: str
    return_type: str
    file_format: str
    gstin: str
    period: str
    period_label: str
    destination_path: str
    destination_name: str
    status: str
    reason: str
    requested_missing: bool
    selectable: bool
    selected_by_default: bool
    conflict_kind: str = ""
    existing_sha256: str = ""
    existing_paths: list[str] | None = None
    generated_payload: dict[str, Any] | None = None
    sysgen_facts: SysGenFacts | None = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return deepcopy({entry.name: getattr(self, entry.name) for entry in fields(self) if entry.name != "sysgen_facts"})


@dataclass(frozen=True)
class ReturnImportReview:
    selected_dir: str
    scanned_files: int
    items: list[ReturnImportItem]

    def to_dict(self) -> dict[str, Any]:
        return {
            "selected_dir": self.selected_dir,
            "scanned_files": self.scanned_files,
            "items": [item.to_dict() for item in self.items],
            "summary": _summary(self.items),
        }


def _summary(items: list[ReturnImportItem]) -> dict[str, int]:
    return {
        "valid": sum(item.status == "valid" for item in items),
        "requested_missing": sum(item.selectable and item.requested_missing for item in items),
        "other_valid": sum(item.selectable and not item.requested_missing for item in items),
        "invalid": sum(not item.selectable and item.status not in {"already_imported"} for item in items),
        "already_imported": sum(item.status == "already_imported" for item in items),
        "conflicts": sum(item.conflict_kind in {"different_existing", "corrupt_existing"} for item in items),
    }
