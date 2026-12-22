"""Sales reco workbook entrypoints."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from Application.processing.exporters.reco.sales_gstr1.workbook import write_sales_workbook_impl
from Application.processing.reco.common.output_paths import resolve_reco_output_path
from Application.processing.source_files.xlsx_workbook import staged_export_workbook

from .full_reco_rows import STATUS_BOOKS_ONLY, STATUS_EXACT, STATUS_GSTR1_ONLY, STATUS_PROBABLE, STATUS_STRONG
from .prep_sales import SalesRecoWorkbookPayload


def resolve_output_path(*, base_dir: Path, gstin_folder: str, periods: list[str], out_dir: Path | None = None) -> Path:
    return resolve_reco_output_path(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        prefix="GSTR-1 Sales Reco",
        out_dir=out_dir,
    )


def write_sales_workbook(
    *,
    payload: SalesRecoWorkbookPayload,
    out_path: Path,
    progress_callback: Callable[[str], None] | None = None,
    stop_callback: Callable[[], bool] | None = None,
    export_metadata: dict | None = None,
) -> Path:
    expected = {"Summary", "full_reco", "trace", "source_files", "books", "gstr1_raw"}
    if payload.books_only is not None:
        expected.add("In books, not in GSTR 1")
    if payload.gstr1_only is not None:
        expected.add("In GSTR 1, not in books")
    with staged_export_workbook(out_path, expected_sheets=expected, stop_callback=stop_callback) as staged:
        write_sales_workbook_impl(
            payload=payload, out_path=staged, progress_callback=progress_callback,
            stop_callback=stop_callback, export_metadata=export_metadata,
        )
    return Path(out_path)


__all__ = [
    "resolve_output_path",
    "write_sales_workbook",
    "STATUS_EXACT",
    "STATUS_PROBABLE",
    "STATUS_STRONG",
    "STATUS_BOOKS_ONLY",
    "STATUS_GSTR1_ONLY",
]
