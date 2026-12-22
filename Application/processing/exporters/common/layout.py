from __future__ import annotations

from dataclasses import dataclass

from openpyxl.utils import get_column_letter

from .styles import CENTER_ALIGNMENT, DETAIL_HEADER_FILL, DETAIL_HEADER_FONT, HEADER_FONT


@dataclass(frozen=True)
class SheetOptions:
    freeze_panes: str | None = "A2"
    hide_gridlines: bool = False
    tab_color: str | None = None


def apply_header_filter(ws, header_row: int = 1) -> None:
    """Turn on Excel filter buttons over a data sheet whose column headers are on ``header_row``.

    Excel Tables carry their own filter, and a placeholder sheet without headers gets none.
    """
    if ws.tables or not any(cell.value not in (None, "") for cell in ws[header_row]):
        return
    if ws.max_column < 2 and ws.max_row <= header_row:
        return
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(ws.max_column)}{max(ws.max_row, header_row)}"


def apply_sheet_options(ws, options: SheetOptions) -> None:
    if options.freeze_panes:
        ws.freeze_panes = options.freeze_panes
    ws.sheet_view.showGridLines = not bool(options.hide_gridlines)
    if options.tab_color:
        ws.sheet_properties.tabColor = options.tab_color


def apply_standard_header_alignment(ws) -> None:
    for column in range(1, ws.max_column + 1):
        cell = ws.cell(row=1, column=column)
        cell.alignment = CENTER_ALIGNMENT
        cell.font = HEADER_FONT


def apply_detail_header_style(ws) -> None:
    for column in range(1, ws.max_column + 1):
        cell = ws.cell(row=1, column=column)
        cell.alignment = CENTER_ALIGNMENT
        cell.font = DETAIL_HEADER_FONT
        cell.fill = DETAIL_HEADER_FILL
