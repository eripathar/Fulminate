from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Literal

from Application.business_rules.period_rules import (
    current_fy_start_year,
    format_period_label,
    get_fy_periods,
    period_to_fy,
)

ApplicationKind = Literal["appeal", "drc03"]
MATRIX_START_PERIOD = "072017"


@dataclass(frozen=True)
class ExtendedMatrixColumn:
    key: str
    group_label: str
    label: str
    actionable: bool
    visible: bool
    phase: str
    application_type: ApplicationKind | None = None


EXTENDED_MATRIX_COLUMNS: tuple[ExtendedMatrixColumn, ...] = (
    ExtendedMatrixColumn("appeal_basic", "Appeal", "Basic", True, True, "Basic", "appeal"),
    ExtendedMatrixColumn("appeal_detailed", "Appeal", "Detailed", False, True, "Coming soon"),
    ExtendedMatrixColumn("drc03_basic", "DRC-03", "Basic", True, True, "Basic", "drc03"),
    ExtendedMatrixColumn("drc03_detailed", "DRC-03", "Detailed", False, True, "Coming soon"),
)

EXTENDED_MATRIX_COLUMNS_BY_KEY = {column.key: column for column in EXTENDED_MATRIX_COLUMNS}


def iter_visible_groups() -> list[tuple[str, list[ExtendedMatrixColumn]]]:
    groups: dict[str, list[ExtendedMatrixColumn]] = {}
    for column in EXTENDED_MATRIX_COLUMNS:
        if column.visible:
            groups.setdefault(column.group_label, []).append(column)
    return list(groups.items())


def _periods_to_current_month(today: date | None = None) -> list[str]:
    current = today or date.today()
    current_key = (current.year, current.month)
    periods: list[str] = []
    for start_year in range(2017, current_fy_start_year(current) + 1):
        for period in get_fy_periods(start_year):
            key = (int(period[2:]), int(period[:2]))
            if key >= (2017, 7) and key <= current_key:
                periods.append(period)
    return periods


def _month_key(period: str) -> str:
    return f"{period[2:]}-{period[:2]}"


def _chronological_period_key(period: str) -> tuple[int, int]:
    """Return a sortable year/month key for the UI's MMYYYY period format."""
    return int(period[2:]), int(period[:2])


def _cell_for(column: ExtendedMatrixColumn, months: dict[str, Any], period: str) -> dict[str, Any]:
    if not column.actionable:
        return {"state": "disabled", "actionable": False, "disabled": True, "selected": False, "phase": column.phase, "meta": None}
    record = months.get(_month_key(period), {})
    succeeded = record.get("scan_status") == "succeeded"
    coverage = str(record.get("coverage") or "")
    state = "partial" if succeeded and coverage == "partial" else "available" if succeeded else "missing"
    return {
        "state": state,
        "actionable": True,
        "disabled": False,
        "selected": False,
        "phase": column.phase,
        "meta": {
            "checked_at": record.get("checked_at"),
            "coverage": coverage or None,
            "rows": int(record.get("rows") or 0),
        } if succeeded else None,
    }


def build_extended_matrix(
    *,
    gstin_folder: str,
    appeal_page: dict[str, Any],
    drc03_page: dict[str, Any],
    today: date | None = None,
) -> dict[str, Any]:
    pages = {"appeal": appeal_page, "drc03": drc03_page}
    groups = iter_visible_groups()
    columns = [column for _label, items in groups for column in items]
    periods = _periods_to_current_month(today)
    rows_by_period: dict[str, dict[str, Any]] = {}
    for period in periods:
        cells = {
            column.key: _cell_for(column, pages[column.application_type]["months"] if column.application_type else {}, period)
            for column in columns
        }
        rows_by_period[period] = {"period": period, "label": format_period_label(period), "cells": cells}

    years: list[dict[str, Any]] = []
    for fy in sorted({period_to_fy(period) for period in periods}, reverse=True):
        fy_rows = [rows_by_period[period] for period in reversed(get_fy_periods(fy)) if period in rows_by_period]
        summaries: dict[str, dict[str, Any]] = {}
        for column in columns:
            states = [row["cells"][column.key]["state"] for row in fy_rows]
            present = sum(state in {"available", "partial"} for state in states)
            summaries[column.key] = {
                "available_count": present,
                "total_count": len(fy_rows),
                "is_partial": 0 < present < len(fy_rows) or "partial" in states,
            }
        years.append({"fy": fy, "label": fy, "rows": fy_rows, "column_summaries": summaries})

    return {
        "gstin_folder": gstin_folder,
        "revision": f"{appeal_page.get('store_revision', 0)}:{drc03_page.get('store_revision', 0)}",
        "sync_in_progress": False,
        "last_synced_at": None,
        "last_error": "",
        "groups": [
            {"group_label": label, "columns": [
                {"key": column.key, "label": column.label, "actionable": column.actionable, "visible": column.visible, "phase": column.phase}
                for column in items
            ]}
            for label, items in groups
        ],
        "financial_years": years,
    }


def validate_matrix_items(items: Iterable[dict[str, str]], *, today: date | None = None) -> list[tuple[str, ExtendedMatrixColumn]]:
    valid_periods = set(_periods_to_current_month(today))
    selected: list[tuple[str, ExtendedMatrixColumn]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        period = str(item.get("period") or "")
        column = EXTENDED_MATRIX_COLUMNS_BY_KEY.get(str(item.get("column_key") or ""))
        if period not in valid_periods or column is None or not column.visible or not column.actionable or column.application_type is None:
            raise ValueError("Select visible Basic cells from the current Downloads matrix.")
        key = (period, column.key)
        if key not in seen:
            selected.append((period, column))
            seen.add(key)
    if not selected:
        raise ValueError("Select at least one Basic cell before starting checks.")
    # Keep application types together, while running each type oldest-to-newest.
    # The matrix is displayed newest-first, but portal checks use chronological
    # order.  The column index preserves Appeal before DRC-03.
    return sorted(selected, key=lambda item: (EXTENDED_MATRIX_COLUMNS.index(item[1]), _chronological_period_key(item[0])))
