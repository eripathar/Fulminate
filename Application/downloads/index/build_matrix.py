from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterable

from Application.business_rules.period_rules import current_fy_start_year, format_period_label, get_fy_periods, period_to_fy
from Application.downloads.availability_catalog import (
    ACTIONABLE_DOWNLOAD_KEYS,
    CELL_STATE_AVAILABLE,
    CELL_STATE_CORRUPT,
    CELL_STATE_DISABLED,
    CELL_STATE_MISSING,
    CELL_STATE_PLACEHOLDER,
    DOWNLOAD_MATRIX_COLUMNS,
    PLACEHOLDER_DOWNLOAD_KEYS,
    iter_download_groups,
)
from Application.downloads.index.file_locations import availability_db_path
from Application.processing.clients.folders import resolve_existing_folder_for_gstin

GST_MATRIX_START_PERIOD = "072017"
GST_MATRIX_START_FY = 2017
TDS_TCS_PDF_COLUMN = "GSTR2X_pdf"


def build_group_metadata() -> list[dict[str, object]]:
    return [
        {
            "group_label": group_label,
            "columns": [
                {
                    "key": column.key,
                    "label": column.label,
                    "actionable": column.actionable and column.key != TDS_TCS_PDF_COLUMN,
                    "visible": column.visible,
                    "phase": column.phase,
                }
                for column in columns
            ],
        }
        for group_label, columns in iter_download_groups()
    ]


def resolve_gstin_folder(download_root: Path, gstin_folder: str = "", gstin: str = "") -> str:
    folder = str(gstin_folder or "").strip()
    if folder:
        return folder
    return str(resolve_existing_folder_for_gstin(download_root, str(gstin or "").strip().upper()) or "").strip()


def default_matrix_periods(download_root: Path, gstin_folder: str, available_fys: Iterable[str]) -> list[str]:
    current_start = current_fy_start_year()
    # Keep the downloads matrix visible across the full GST timeline, even when
    # the client registered later and has no historical files yet.
    earliest_start = GST_MATRIX_START_FY
    today = date.today()
    current_period_key = (today.year, today.month)
    periods: list[str] = []
    for fy_start in range(earliest_start, current_start + 1):
        periods.extend(
            period for period in get_fy_periods(fy_start)
            if period_to_sort_key(period) >= period_to_sort_key(GST_MATRIX_START_PERIOD)
            and period_to_sort_key(period) <= current_period_key
        )
    return periods


def period_to_sort_key(period: str) -> tuple[int, int]:
    token = str(period or "").strip()
    if len(token) != 6 or not token.isdigit():
        raise ValueError(f"Invalid period: {period}")
    return int(token[2:]), int(token[:2])


def matrix_row_template(period: str) -> dict[str, object]:
    return {
        "period": period,
        "label": format_period_label(period),
        "cells": {
            column.key: {
                "state": (
                    CELL_STATE_DISABLED if column.key == TDS_TCS_PDF_COLUMN
                    else CELL_STATE_PLACEHOLDER if column.key in PLACEHOLDER_DOWNLOAD_KEYS
                    else CELL_STATE_MISSING
                ),
                "actionable": column.actionable and column.key != TDS_TCS_PDF_COLUMN,
                "disabled": not column.actionable or column.key == TDS_TCS_PDF_COLUMN,
                "selected": False,
                "phase": column.phase,
                "meta": None,
            }
            for column in DOWNLOAD_MATRIX_COLUMNS
        },
    }


def build_download_matrix(download_root: Path, gstin_folder: str) -> dict[str, object]:
    from Application.downloads.index.find_files import client_index_state, read_client_snapshot
    snapshot = read_client_snapshot(availability_db_path(Path(download_root), gstin_folder), Path(download_root), gstin_folder)
    rows, revision, sync_state = snapshot.rows, snapshot.revision, snapshot.sync_state
    available_fys = {str(row[3]) for row in rows if str(row[3] or "").strip()}
    period_rows = {period: matrix_row_template(period) for period in default_matrix_periods(download_root, gstin_folder, available_fys)}
    grouped_files: Dict[tuple[str, str], list[dict[str, object]]] = {}

    for row in rows:
        period = str(row[4])
        column_key = str(row[5])
        if period not in period_rows or column_key not in ACTIONABLE_DOWNLOAD_KEYS:
            continue
        grouped_files.setdefault((period, column_key), []).append(
            {
                "file_path": str(row[0]),
                "artifact_id": str(row[16]),
                "group_complete": bool(row[18]),
                "is_multipart": bool(row[11]),
                "file_name": str(row[8] or ""),
                "file_size_bytes": int(row[9] or 0),
                "health_state": str(row[10] or CELL_STATE_MISSING),
                "last_seen_at": row[14].isoformat() if row[14] else None,
                "deleted_at": row[15].isoformat() if row[15] else None,
            }
        )

    for (period, column_key), items in grouped_files.items():
        cell = period_rows[period]["cells"][column_key]
        available_items = [item for item in items if item["health_state"] == CELL_STATE_AVAILABLE]
        corrupt_items = [item for item in items if item["health_state"] == CELL_STATE_CORRUPT]
        if corrupt_items:
            state = CELL_STATE_CORRUPT
        elif column_key == 'GSTR1_zip' and available_items:
            state = CELL_STATE_AVAILABLE if any(item['group_complete'] or not item['is_multipart'] for item in available_items) else CELL_STATE_MISSING
        elif column_key == "GSTR2B_json" and available_items:
            state = CELL_STATE_AVAILABLE if all(item["group_complete"] for item in available_items) else CELL_STATE_MISSING
        elif available_items:
            state = CELL_STATE_AVAILABLE
        else:
            state = CELL_STATE_MISSING
        cell["state"] = state
        cell["meta"] = {
            "file_count": len(items),
            "files": items if column_key == 'GSTR1_zip' else items[:4],
        }

    grouped_periods: list[dict[str, object]] = []
    fy_buckets: Dict[str, list[str]] = {}
    for period in period_rows:
        fy_buckets.setdefault(period_to_fy(period), []).append(period)
    for fy in sorted(fy_buckets.keys(), reverse=True):
        fy_rows = [period_rows[period] for period in reversed(get_fy_periods(fy)) if period in period_rows]
        column_summaries = {
            column.key: {
                "available_count": sum(1 for row in fy_rows if row["cells"][column.key]["state"] == CELL_STATE_AVAILABLE),
                "total_count": len(fy_rows),
            }
            for column in DOWNLOAD_MATRIX_COLUMNS
        }
        for summary in column_summaries.values():
            available_count = int(summary["available_count"])
            total_count = int(summary["total_count"])
            summary["is_partial"] = available_count > 0 and available_count < total_count
        grouped_periods.append(
            {
                "fy": fy,
                "label": fy,
                "rows": fy_rows,
                "column_summaries": column_summaries,
            }
        )

    return {
        "gstin_folder": gstin_folder,
        "revision": revision,
        "index_state": client_index_state(snapshot, download_root, gstin_folder),
        "sync_in_progress": sync_state[0],
        "last_synced_at": sync_state[1].isoformat() if sync_state[1] else None,
        "last_error": sync_state[2],
        "groups": build_group_metadata(),
        "financial_years": grouped_periods,
    }
