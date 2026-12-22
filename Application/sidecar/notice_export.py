from __future__ import annotations
from Application.excel_metadata import save_export

from datetime import datetime
from io import BytesIO
from typing import Iterable

from Application.notices.notice_repository import project_notice_business

_HEADERS = (
    "Notice Status", "Notice / Order ID", "Period", "Type", "Description", "Due Status",
    "Follow-up", "Follow-up Due Date", "Issue Date", "Due Date", "Assigned To", "Notes / Comments",
)


def _date(value: object) -> str:
    text = str(value or "").strip()
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return "—"


def build_notice_export(records: Iterable[dict[str, object]], *, client_name: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Notices"
    sheet.append(_HEADERS)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="253243")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for record in records:
        values = record.get("business_fields") or project_notice_business(record)
        due_on = values["due_on"]
        follow_up = values["follow_up"] or "—"
        sheet.append([
            str(values["notice_status"]).title(), values["notice_id"] or "", values["period"] or "", values["type"] or "", values["description"] or "",
            values["due_status"] or "—", follow_up, _date(values["follow_up_due_on"]), _date(values["issued_on"]),
            "Not Applicable" if due_on == "not_applicable" else _date(due_on), values["assigned_to"] or "—", values["notes"] or "",
        ])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        sheet.column_dimensions[get_column_letter(column[0].column)].width = min(max(max(len(str(cell.value or "")) for cell in column) + 2, 12), 42)
        for cell in column:
            # Notice fields are literal data, including values beginning with '='.
            # Set the type explicitly without changing what the user sees.
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    output = BytesIO()
    save_export(workbook, output, 'notices', names=(client_name,))
    return output.getvalue()
