from __future__ import annotations

import shutil
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Iterable

from Application.downloads.availability_sync import parse_availability_path


@dataclass(frozen=True)
class SelectedExistingFile:
    file_path: str
    health_state: str = ""


@dataclass(frozen=True)
class SelectedDownloadCell:
    period: str
    column_key: str
    state: str
    existing_files: tuple[SelectedExistingFile, ...] = ()


@dataclass(frozen=True)
class ArchivedExistingFile:
    original: Path
    archived: Path


def selection_key(period: str, column_key: str) -> str:
    return f"{str(period or '').strip()}:{str(column_key or '').strip()}"


def item_key(item: SelectedDownloadCell) -> str:
    return selection_key(item.period, item.column_key)


def downloaded_item_keys(download_root: Path, file_paths: Iterable[Path]) -> set[str]:
    keys: set[str] = set()
    for path in file_paths:
        parsed = parse_availability_path(Path(path), download_root)
        if parsed is None:
            continue
        keys.add(selection_key(parsed.period, parsed.column_key))
    return keys


def refresh_selected_files(
    download_root: Path, folder: str, items: Iterable[SelectedDownloadCell],
    *, conflict_action: str = "overwrite",
) -> list[SelectedDownloadCell]:
    from Application.downloads.index.check_existing_files import existing_files_for_period

    checked = []
    for item in items:
        files = tuple(
            SelectedExistingFile(str(path), "corrupt" if path.stat().st_size == 0 else "available")
            for path in existing_files_for_period(download_root, folder, item.period, item.column_key)
        )
        has_original = any(file.health_state == "available" for file in files)
        state = "available" if has_original else "corrupt" if files else "missing"
        checked.append(replace(item, state=state, existing_files=files))
    return checked


def delete_corrupt_existing_files(client_root: Path, items: Iterable[SelectedDownloadCell]) -> int:
    deleted = 0
    for item in items:
        if str(item.state).strip().lower() != "corrupt":
            continue
        for existing_file in item.existing_files:
            candidate = _resolve_client_file(client_root, existing_file.file_path)
            if candidate is None or not candidate.exists() or not candidate.is_file():
                continue
            if candidate.stat().st_size != 0:
                continue
            candidate.unlink(missing_ok=True)
            deleted += 1
    return deleted


def archive_existing_files_for_overwrite(
    *,
    client_root: Path,
    selected_items: Iterable[SelectedDownloadCell],
    downloaded_keys: set[str],
) -> list[ArchivedExistingFile]:
    eligible = [item for item in selected_items if item_key(item) in downloaded_keys and item.existing_files]
    if not eligible:
        return []

    archive_root = _next_archive_dir(client_root)
    moved: list[ArchivedExistingFile] = []
    try:
        for item in eligible:
            for existing_file in item.existing_files:
                if str(existing_file.health_state or "").strip().lower() == "corrupt":
                    continue
                source = _resolve_client_file(client_root, existing_file.file_path)
                if source is None or not source.exists() or not source.is_file():
                    continue
                destination = _archive_destination(archive_root, client_root, source)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(destination))
                moved.append(ArchivedExistingFile(original=source, archived=destination))
    except OSError:
        restore_archived_files(moved)
        raise
    return moved


def restore_archived_files(files: Iterable[ArchivedExistingFile]) -> None:
    for item in reversed(tuple(files)):
        if not item.archived.exists():
            continue
        item.original.parent.mkdir(parents=True, exist_ok=True)
        item.original.unlink(missing_ok=True)
        shutil.move(str(item.archived), str(item.original))


def _resolve_client_file(client_root: Path, raw_path: str) -> Path | None:
    candidate = Path(str(raw_path or "")).expanduser()
    if not candidate.is_absolute():
        candidate = client_root / candidate
    try:
        resolved_client_root = client_root.resolve()
        resolved_candidate = candidate.resolve(strict=False)
        resolved_candidate.relative_to(resolved_client_root)
    except Exception:
        return None
    return resolved_candidate


def _next_archive_dir(client_root: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d")
    for index in range(1, 1000):
        candidate = client_root / f"old_downloads_archived_on_{stamp}_{index:03d}"
        if not candidate.exists():
            return candidate
    raise RuntimeError("Could not allocate archive folder for overwrite batch.")


def _archive_destination(archive_root: Path, client_root: Path, source: Path) -> Path:
    try:
        relative = source.resolve(strict=False).relative_to(client_root.resolve())
        destination = archive_root / relative
    except Exception:
        destination = archive_root / source.name

    if not destination.exists():
        return destination

    suffix = destination.suffix
    stem = destination.stem
    parent = destination.parent
    for index in range(1, 1000):
        candidate = parent / f"{stem}_{index:03d}{suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Could not allocate archive destination for {source.name}.")
