from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import HTTPException, UploadFile


WorkbookSheets = Callable[[Path], list[str]]


def selected_input_response(
    payload: dict[str, Any], *, workbook_label: str, get_sheet_names: WorkbookSheets
) -> dict[str, object]:
    folder = str(payload.get("gstin_folder") or "").strip()
    raw_path = str(payload.get("path") or "").strip()
    if not folder:
        raise HTTPException(status_code=400, detail="gstin_folder is required")
    if not raw_path:
        raise HTTPException(status_code=400, detail="path is required")
    selected_path = Path(raw_path).resolve()
    if not selected_path.exists() or not selected_path.is_file():
        raise HTTPException(status_code=404, detail=f"File does not exist: {selected_path}")
    if selected_path.suffix.lower() not in {".xlsx", ".xls", ".csv"}:
        raise HTTPException(
            status_code=400,
            detail=f"Only .xlsx, .xls, and .csv files are supported for the {workbook_label} workbook.",
        )
    return _file_response(selected_path, get_sheet_names)


async def store_uploaded_input(
    *,
    gstin_folder: str,
    base_imports_dir: Path,
    file: UploadFile,
    get_sheet_names: WorkbookSheets,
) -> dict[str, object]:
    folder = str(gstin_folder or "").strip()
    if not folder:
        raise HTTPException(status_code=400, detail="gstin_folder is required")
    upload_name = Path(str(file.filename or "upload.bin")).name
    if not upload_name:
        raise HTTPException(status_code=400, detail="Uploaded file name is invalid")
    target_dir = default_import_batch_dir(base_imports_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = next_available_path(target_dir, upload_name)
    try:
        target_path.write_bytes(await file.read())
        return _file_response(target_path, get_sheet_names)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to store uploaded file: {exc}") from exc


def next_available_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        numbered = directory / f"{candidate.stem}_{index:03d}{candidate.suffix}"
        if not numbered.exists():
            return numbered
    raise RuntimeError(f"Could not allocate a filename for {filename}")


def default_import_batch_dir(base_imports_dir: Path) -> Path:
    return base_imports_dir / f"{datetime.now().strftime('%d%m%Y')}_001"


def _file_response(path: Path, get_sheet_names: WorkbookSheets) -> dict[str, object]:
    sheet_names: list[str] = []
    if path.suffix.lower() in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
        try:
            sheet_names = get_sheet_names(path)
        except Exception:
            sheet_names = []
    return {"stored_path": str(path), "file_name": path.name, "sheet_names": sheet_names}


def register_input_sheets(path: Path, *, allow_csv: bool = True, allow_zip: bool = False) -> list[str]:
    from Application.processing.source_files.xlsx_workbook import XLSX_INPUT_SUFFIXES, xlsx_sheet_names

    suffix = path.suffix.lower()
    if (allow_csv and suffix == ".csv") or (allow_zip and suffix == ".zip"):
        return []
    if suffix not in XLSX_INPUT_SUFFIXES:
        raise ValueError("Select a supported workbook file.")
    return xlsx_sheet_names(path)
