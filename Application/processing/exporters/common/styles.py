from __future__ import annotations

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

STATUS_FILL_EXACT = PatternFill(fill_type="solid", fgColor="FFE9F7EF")
STATUS_FILL_STRONG = PatternFill(fill_type="solid", fgColor="FFFFF2CC")
STATUS_FILL_PROBABLE = PatternFill(fill_type="solid", fgColor="FFFCE5CD")
STATUS_FILL_MISMATCH = PatternFill(fill_type="solid", fgColor="FFF8D7DA")
STATUS_FILL_SECONDARY_ONLY = PatternFill(fill_type="solid", fgColor="FFD1ECF1")

HEADER_FONT = Font(bold=True)
DETAIL_HEADER_FONT = Font(bold=True, color="FF1F3654")
DETAIL_HEADER_FILL = PatternFill(patternType="solid", start_color="FFA0B8D8", end_color="FFA0B8D8")
BODY_FONT = Font(bold=False)

CENTER_ALIGNMENT = Alignment(horizontal="center", vertical="center")
LEFT_ALIGNMENT = Alignment(horizontal="left", vertical="center")
RIGHT_ALIGNMENT = Alignment(horizontal="right", vertical="center")
WRAP_CENTER_ALIGNMENT = Alignment(horizontal="center", vertical="center", wrap_text=True)

THIN_SIDE = Side(style="thin", color="D0D0D0")
THIN_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)

TABLE_STYLE_MEDIUM_9 = "TableStyleMedium9"

__all__ = [
    "BODY_FONT",
    "CENTER_ALIGNMENT",
    "DETAIL_HEADER_FILL",
    "DETAIL_HEADER_FONT",
    "HEADER_FONT",
    "LEFT_ALIGNMENT",
    "RIGHT_ALIGNMENT",
    "STATUS_FILL_EXACT",
    "STATUS_FILL_MISMATCH",
    "STATUS_FILL_PROBABLE",
    "STATUS_FILL_SECONDARY_ONLY",
    "STATUS_FILL_STRONG",
    "TABLE_STYLE_MEDIUM_9",
    "THIN_BORDER",
    "WRAP_CENTER_ALIGNMENT",
]
