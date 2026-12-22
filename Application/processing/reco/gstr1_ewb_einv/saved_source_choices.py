"""Resolve saved originals without silently combining replacement downloads."""
from pathlib import Path

from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.source_files.select_files import select_files
from Application.processing.source_files.outward_files import require_outward_file_choice


def resolve_saved_source(root: Path, folder: str, fy: str, kind: str, chosen_paths: list[Path] | None = None) -> tuple[Path, ...] | None:
    selected = select_files(root, folder, get_fy_periods(fy), kind, "json" if kind == "GSTR1" else "all", fy=fy)
    available = tuple(path for files in selected.files.values() for path in files)
    if chosen_paths is not None:
        chosen = tuple(dict.fromkeys(Path(path).resolve() for path in chosen_paths))
        if any(path not in available for path in chosen):
            raise ValueError("Choose validated saved originals for the selected client and financial year.")
        return chosen or None
    if kind in {"EWB", "EINV"}:
        require_outward_file_choice(available, kind, {path: file.period for path, file in selected.validated.items()})
    return available or None
