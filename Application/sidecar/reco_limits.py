"""Compatibility limits for legacy synchronous reconciliation preparation."""
from __future__ import annotations

import csv
from pathlib import Path

from Application.sidecar.models import RecoApiRequest
from Application.sidecar.tally_import_store import tally_import_store

LEGACY_PREPARE_ROW_LIMIT = 5_000


class LegacyPrepareTooLargeError(ValueError):
    pass


def enforce_legacy_prepare_limit(request: RecoApiRequest) -> None:
    counts = [len(request.purchase_rows)]
    if request.purchase_import_ref:
        counts.append(tally_import_store.row_count(request.purchase_import_ref))
    for raw in (request.purchase_register_xlsx, request.anchor_path, request.satellite_1_path):
        if raw:
            count = _workbook_row_count(Path(raw))
            if count is not None:
                counts.append(count)
    if max(counts, default=0) > LEGACY_PREPARE_ROW_LIMIT:
        raise LegacyPrepareTooLargeError(
            f"Legacy synchronous preparation supports at most {LEGACY_PREPARE_ROW_LIMIT:,} source rows. "
            "Use /api/reco/prepare-job for large reconciliations."
        )


def _workbook_row_count(path: Path) -> int | None:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                return max(0, sum(1 for _row in csv.reader(handle)) - 1)
        except OSError:
            return None
    if suffix not in {".xlsx", ".xls", ".xlsm", ".xltx", ".xltm"}:
        return None
    try:
        from Application.processing.source_files.xlsx_workbook import open_xlsx

        with open_xlsx(path) as workbook:
            return max((max(0, (sheet.max_row or 1) - 1) for sheet in workbook.worksheets), default=0)
    except Exception:
        return None


__all__ = ["LEGACY_PREPARE_ROW_LIMIT", "LegacyPrepareTooLargeError", "enforce_legacy_prepare_limit"]
