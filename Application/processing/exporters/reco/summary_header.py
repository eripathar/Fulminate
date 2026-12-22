"""Shared identity and period header for reconciliation workbooks."""
from __future__ import annotations

from math import ceil

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from Application.business_rules.period_rules import format_period_segments
from Application.processing.clients.identity import ClientIdentity, resolve_client_identity


_EDGE = Side(style="thin", color="D0D0D0")
SUMMARY_BORDER = Border(left=_EDGE, right=_EDGE, top=_EDGE, bottom=_EDGE)
_TITLE_FILL = PatternFill(fill_type="solid", fgColor="2E4057")
_CONTEXT_FILL = PatternFill(fill_type="solid", fgColor="EDF1F5")
_ALIGNMENT = Alignment(horizontal="left", vertical="center", wrap_text=True)


def summary_identity(metadata: dict | None) -> ClientIdentity | None:
    if metadata and metadata.get("base_dir") and metadata.get("folder"):
        return resolve_client_identity(metadata["base_dir"], metadata["folder"])
    return None


def write_reco_summary_header(
    ws, identity: ClientIdentity | None, periods, *, columns: int, context: str = "", first_column: int = 1,
) -> None:
    last_column = first_column + columns - 1
    for col in range(first_column, last_column + 1):
        cell = ws.cell(1, col)
        cell.fill = _TITLE_FILL
        cell.border = SUMMARY_BORDER
    title = ws.cell(1, first_column, "Reco Summary")
    title.font = Font(bold=True, color="FFFFFF", size=13)
    title.alignment = _ALIGNMENT
    ws.row_dimensions[1].height = 24
    if identity is None:
        return

    company = identity.display_name or "Company name unavailable"
    ws.merge_cells(start_row=1, start_column=first_column + 1, end_row=1, end_column=last_column)
    name = ws.cell(1, first_column + 1, company)
    name.data_type = "s"
    name.font = Font(bold=True, color="FFFFFF", size=15)
    name.fill = _TITLE_FILL
    name.alignment = _ALIGNMENT
    width = sum(
        dimension.width if (dimension := ws.column_dimensions.get(get_column_letter(col))) else 13
        for col in range(first_column + 1, last_column + 1)
    )
    ws.row_dimensions[1].height = min(408, 24 * ceil(len(company) / max(1, min(60, int(width * 0.75)))))

    if not context:
        context = f"Reconciliation period {format_period_segments(periods) or 'unavailable'}"
    subtitle = f"GSTIN {identity.gstin or 'unavailable'} | {context}"
    ws.merge_cells(start_row=2, start_column=first_column, end_row=2, end_column=last_column)
    cell = ws.cell(2, first_column, subtitle)
    cell.font = Font(bold=True, size=10)
    cell.fill = _CONTEXT_FILL
    cell.alignment = _ALIGNMENT
    ws.row_dimensions[2].height = min(408, 18 * ceil(len(subtitle) / max(1, min(100, int(width)))))
