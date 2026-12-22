"""
gstr3b_exporter_styles.py
--------------------------
Low-level drawing primitives and value helpers for the GSTR-3B Excel exporter.
"""

from __future__ import annotations

from typing import List, Tuple

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from Application.processing.parsers.gstr3bjson_full import GSTR3BRecord


# ---------------------------------------------------------------------------
# Palette — pastel, matching existing app exports
# ---------------------------------------------------------------------------

C_HEADER_BG   = "B8CCE4"   # Soft blue — main section headers
C_SUBHEAD_BG  = "DAE8F5"   # Lighter blue — sub-section headers
C_COL_HEAD_BG = "D6E4F0"   # Month column axis headers
C_ROW_ALT     = "EBF3FB"   # Alternating data row tint
C_TOTAL_BG    = "FFF2CC"   # Yellow — total rows
C_WHITE       = "FFFFFF"
C_BLACK       = "000000"
C_DARK_TEXT   = "1F2D3D"

NUM_FMT   = "#,##0.00"
NUM_FMT_Z = '#,##0.00;[Red]-#,##0.00;"-"'   # zero shown as dash

# FY month order Apr→Mar — same ordering as shared.period_sort_key
_FY_MONTH_ORDER = ["04", "05", "06", "07", "08", "09", "10", "11", "12", "01", "02", "03"]
_MONTH_LABELS = {
    "01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr",
    "05": "May", "06": "Jun", "07": "Jul", "08": "Aug",
    "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec",
}


# ---------------------------------------------------------------------------
# Style factories
# ---------------------------------------------------------------------------

def _font(bold: bool = False, size: int = 10, color: str = C_BLACK,
          name: str = "Arial") -> Font:
    return Font(bold=bold, size=size, color=color, name=name)


def _fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color)


def _align(h: str = "left", v: str = "center", wrap: bool = False) -> Alignment:
    return Alignment(horizontal=h, vertical=v, wrap_text=wrap)


def _thin_border() -> Border:
    thin = Side(style="thin", color="BFBFBF")
    return Border(left=thin, right=thin, top=thin, bottom=thin)


# ---------------------------------------------------------------------------
# Sheet wrapper
# ---------------------------------------------------------------------------

class _Sheet:
    """Thin wrapper around an openpyxl Worksheet for convenient cell writing."""

    def __init__(self, ws):
        self.ws = ws

    def cell(self, row: int, col: int, value=None, *, bold: bool = False,
             font_size: int = 10, fg: str = C_WHITE, font_color: str = C_BLACK,
             align: str = "left", wrap: bool = False,
             num_fmt: str = None, border: bool = True):
        c = self.ws.cell(row=row, column=col, value=value)
        c.font      = _font(bold, font_size, font_color)
        c.fill      = _fill(fg)
        c.alignment = _align(align, "center", wrap)
        if num_fmt:
            c.number_format = num_fmt
        if border:
            c.border = _thin_border()
        return c

    def merge(self, r1: int, c1: int, r2: int, c2: int, value=None, **kw):
        self.ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
        self.cell(r1, c1, value, **kw)


# ---------------------------------------------------------------------------
# Row builders
# ---------------------------------------------------------------------------

def _section_row(sh: _Sheet, row: int, ncols: int, label: str, level: int = 1) -> None:
    """Draw a full-width section header. level 1=main, 2=sub, 3=sub-sub."""
    bg = [C_HEADER_BG, C_SUBHEAD_BG, C_COL_HEAD_BG][min(level, 3) - 1]
    total_cols = ncols + 2
    sh.merge(row, 1, row, total_cols, label,
             bold=True, fg=bg, font_color=C_DARK_TEXT,
             align="left", font_size=10 if level > 1 else 11)
    sh.ws.row_dimensions[row].height = 18 if level == 1 else 15


def _col_headers(sh: _Sheet, row: int, cols: List[Tuple[str, str]]) -> None:
    """Draw 'Particulars' + month labels + 'Total' header row."""
    total_col = len(cols) + 2
    sh.cell(row, 1, "Particulars",
            bold=True, fg=C_HEADER_BG, font_color=C_DARK_TEXT, align="center")
    for i, (_, lbl) in enumerate(cols, start=2):
        sh.cell(row, i, lbl,
                bold=True, fg=C_HEADER_BG, font_color=C_DARK_TEXT, align="center")
    sh.cell(row, total_col, "Total",
            bold=True, fg=C_COL_HEAD_BG, font_color=C_DARK_TEXT, align="center")
    sh.ws.row_dimensions[row].height = 20


def _data_row(sh: _Sheet, row: int, label: str, values: List[float],
              indent: int = 0, is_total: bool = False, bg: str = None) -> None:
    """Write one labelled data row with a SUM formula in the total column."""
    ncols = len(values)
    total_col = ncols + 2
    bg_row = bg or (C_TOTAL_BG if is_total else (C_ROW_ALT if row % 2 == 0 else C_WHITE))
    prefix = "  " * indent

    sh.cell(row, 1, prefix + label,
            bold=is_total, fg=bg_row, align="left", wrap=True)
    for i, val in enumerate(values, start=2):
        sh.cell(row, i, val,
                bold=is_total, fg=bg_row, align="right", num_fmt=NUM_FMT_Z)

    if ncols > 0:
        first = get_column_letter(2)
        last  = get_column_letter(ncols + 1)
        sh.cell(row, total_col,
                f"=SUM({first}{row}:{last}{row})",
                bold=is_total,
                fg=C_TOTAL_BG if is_total else bg_row,
                align="right", num_fmt=NUM_FMT_Z)
    sh.ws.row_dimensions[row].height = 15


def _blank_row(sh: _Sheet, row: int, ncols: int) -> None:
    for c in range(1, ncols + 3):
        sh.cell(row, c, None, fg=C_WHITE, border=False)
    sh.ws.row_dimensions[row].height = 6


# ---------------------------------------------------------------------------
# Column layout helpers
# ---------------------------------------------------------------------------

def _build_columns(records: List[GSTR3BRecord]) -> List[Tuple[str, str]]:
    """Return ordered (period_code, label) for all months present, Apr→Mar."""
    present = {r.period_code[:2]: r.period_code for r in records}
    return [
        (present[mm], _MONTH_LABELS[mm])
        for mm in _FY_MONTH_ORDER
        if mm in present
    ]


def _by_code(records: List[GSTR3BRecord]) -> dict:
    return {r.period_code: r for r in records}


def _vals(rbc: dict, cols: List[Tuple[str, str]], attr: str) -> List[float]:
    return [getattr(rbc.get(code), attr, 0.0) or 0.0 for code, _ in cols]


def _vals_many(rbc: dict, cols: List[Tuple[str, str]], *attrs: str) -> List[float]:
    result = []
    for code, _ in cols:
        rec = rbc.get(code)
        result.append(sum(getattr(rec, a, 0.0) or 0.0 for a in attrs) if rec else 0.0)
    return result
