from __future__ import annotations

from typing import Iterable, List, Tuple

from Application.business_rules.period_rules import sort_periods_fiscal


def selected_periods_from_cells(selected_cells: Iterable[Tuple[str, str]]) -> List[str]:
    return sort_periods_fiscal(
        period
        for period, _format_key in selected_cells
        if str(period).strip()
    )


def has_status_selection(selected_cells: Iterable[Tuple[str, str]]) -> bool:
    return any(True for _ in selected_cells)
