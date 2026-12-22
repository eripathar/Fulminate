from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass(frozen=True)
class FileStatusCellRecord:
    enabled: bool
    available: bool
    selected: bool


@dataclass(frozen=True)
class FileStatusPeriodRowRecord:
    period: str
    period_label: str
    fy: str
    cells: Dict[str, FileStatusCellRecord] = field(default_factory=dict)


@dataclass(frozen=True)
class FileStatusSectionRecord:
    fy: str
    rows: List[FileStatusPeriodRowRecord] = field(default_factory=list)


@dataclass(frozen=True)
class FileStatusSnapshot:
    source_mode: str
    sections: List[FileStatusSectionRecord] = field(default_factory=list)

    def to_widget_rows(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for section in self.sections:
            rows.append({"row_type": "separator", "label": f"FY {section.fy}"})
            for row in section.rows:
                rows.append(
                    {
                        "row_type": "period",
                        "period": row.period,
                        "period_label": row.period_label,
                        "cells": {
                            key: {
                                "enabled": cell.enabled,
                                "available": cell.available,
                                "selected": cell.selected,
                            }
                            for key, cell in row.cells.items()
                        },
                    }
                )
        return rows
