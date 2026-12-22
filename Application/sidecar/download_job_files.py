from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path

from Application.downloads.availability_sync import parse_availability_path
from Application.downloads.index.register_saved_files import (
    INDEX_FAILURE_CODE,
    INDEX_FAILURE_MESSAGE,
    CommittedPathsMissing,
    delete_event_paths,
    register_saved_files,
    validate_committed_paths,
)
from Application.downloads.redownload import (
    archive_existing_files_for_overwrite,
    downloaded_item_keys,
    refresh_selected_files,
    restore_archived_files,
)


async def index_download_result(
    result, *, job, stats, download_root, client_root, gstin_folder, selected_items, filing_cleanup=None,
) -> None:
    paths = [Path(path) for path in getattr(result, "files", []) or []]
    items = {key: dict(item) for key, item in result.item_results.items()}
    preparation = Counter()
    try:
        if paths:
            if not gstin_folder:
                raise ValueError("The saved files have no selected client.")
            await asyncio.to_thread(register_saved_files, download_root, gstin_folder, paths,
                expected_items={(item.period, item.column_key) for item in selected_items},
                preparation_progress=lambda state: preparation.update([state]))
            if filing_cleanup is not None:
                saved_keys = downloaded_item_keys(download_root, paths)
                cleanup_warning = await filing_cleanup(client_root, selected_items, saved_keys)
                if cleanup_warning:
                    job["cleanup_warning"] = cleanup_warning
            await asyncio.to_thread(delete_event_paths, download_root, [
                Path(existing.file_path) for item in selected_items for existing in item.existing_files
                if not Path(existing.file_path).exists()
            ])
        validate_committed_paths(download_root, paths, items, stats)
        job["indexed_result"] = result
    except Exception as error:
        message = INDEX_FAILURE_MESSAGE
        if isinstance(error, CommittedPathsMissing):
            message = "The download result is missing saved file paths. Use Rescan files in Downloads."
        job["index_error"] = INDEX_FAILURE_CODE
        if message not in job["errors"]:
            job["errors"].insert(0, message)
            job["messages"].append(message)
        result.success = False
        result.completed_with_item_errors = False
        if message not in result.errors:
            result.errors.append(message)
        result.message = message
    finally:
        if preparation:
            job["messages"].append(
                f"SysGen PDFs: {preparation['queued']} queued, {preparation['prepared']} prepared, {preparation['reused']} reused, "
                f"{preparation['partial']} partial, {preparation['failed']} failed."
            )
            if preparation["cache_write_failed"]:
                job["messages"].append("PDFs were saved. Use Rescan files to retry SysGen cache preparation.")



async def promote_download_files(
    result, *, job, staging_download_dir, download_root, client_root,
    gstin_folder, selected_items, filing_promote=None,
):
    downloaded_paths = [Path(file_path) for file_path in getattr(result, "files", []) or []]
    if downloaded_paths:
        expected_items = {(item.period, item.column_key) for item in selected_items}
        for source in downloaded_paths:
            parsed = parse_availability_path(source, staging_download_dir)
            if not source.is_file() or parsed is None or parsed.gstin_folder != gstin_folder or (parsed.period, parsed.column_key) not in expected_items:
                raise ValueError("A staged file does not match the selected client and return.")
        # Recheck actual target folders immediately before archiving replacements.
        selected_items = refresh_selected_files(download_root, gstin_folder, selected_items)
        downloaded_keys = downloaded_item_keys(staging_download_dir, downloaded_paths)
        archived_files = archive_existing_files_for_overwrite(
            client_root=client_root,
            selected_items=selected_items,
            downloaded_keys=downloaded_keys,
        )
        if archived_files:
            job["messages"].append(
                f"Archived {len(archived_files)} existing file(s) before promotion."
            )
        promoted_paths: list[Path] = []
        try:
            for source in downloaded_paths:
                try:
                    relative = source.resolve().relative_to(staging_download_dir.resolve())
                except ValueError as exc:
                    raise ValueError("A staged file is outside this download's staging folder.") from exc
                destination = (download_root / relative).resolve()
                destination.relative_to(client_root)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if filing_promote is not None:
                    if not await filing_promote(job, result, source, destination, download_root, archived_files):
                        continue
                else:
                    destination.unlink(missing_ok=True)
                    source.replace(destination)
                promoted_paths.append(destination)
        except (Exception, asyncio.CancelledError):
            for promoted in promoted_paths:
                promoted.unlink(missing_ok=True)
            restore_archived_files(archived_files)
            raise
        result.files = promoted_paths

    return selected_items
