from __future__ import annotations

import asyncio
from pathlib import Path

from Application.downloads.index.register_saved_files import (
    INDEX_FAILURE_CODE, INDEX_FAILURE_MESSAGE, delete_event_paths, register_saved_files,
)
from Application.sidecar.downloads_runtime import get_downloads_runtime


async def index_imported_files(download_root: Path, gstin_folder: str, result) -> tuple[dict, str]:
    error_code = ""
    try:
        if result.imported_files and not result.saved_paths:
            raise ValueError("Saved import paths were not provided.")
        await asyncio.to_thread(register_saved_files, download_root, gstin_folder,
                               [Path(path) for path in result.saved_paths], source="manual_import")
        await asyncio.to_thread(delete_event_paths, download_root,
                               [Path(path) for path in result.replaced_paths if not Path(path).exists()])
    except Exception:
        error_code = INDEX_FAILURE_CODE
        result.messages.append(INDEX_FAILURE_MESSAGE)
    matrix = get_downloads_runtime(download_root).get_matrix_payload(gstin_folder=gstin_folder)
    return matrix, error_code
