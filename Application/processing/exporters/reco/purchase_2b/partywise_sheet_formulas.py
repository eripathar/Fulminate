"""Formula and cell helpers for the purchase reco Partywise sheet."""

from __future__ import annotations

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

LEFT = Alignment(horizontal="left", vertical="center")
CENTER = Alignment(horizontal="center", vertical="center")
RIGHT = Alignment(horizontal="right", vertical="center")
THIN = Side(style="thin", color="D0D0D0")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
TITLE_FILL = PatternFill(fill_type="solid", start_color="2E4057", end_color="2E4057")
HEADER_FILL = PatternFill(fill_type="solid", start_color="34495E", end_color="34495E")
TOTAL_FILL = PatternFill(fill_type="solid", start_color="E8EAF6", end_color="E8EAF6")
AT_RISK_FILL = PatternFill(fill_type="solid", start_color="FFCDD2", end_color="FFCDD2")
ACTION_OK_FILL = PatternFill(fill_type="solid", start_color="E9F7EF", end_color="E9F7EF")
ROW_RISK_HIGH_FILL = PatternFill(fill_type="solid", start_color="FFF8E1", end_color="FFF8E1")
ROW_RISK_LOW_FILL = PatternFill(fill_type="solid", start_color="FFFDE7", end_color="FFFDE7")
ROW_ALT_FILL = PatternFill(fill_type="solid", start_color="FAFAFA", end_color="FAFAFA")
ROW_BASE_FILL = PatternFill(fill_type="solid", start_color="FFFFFF", end_color="FFFFFF")
STATUS_FILLS = {
    "Exact": PatternFill(fill_type="solid", start_color="E9F7EF", end_color="E9F7EF"),
    "Strong": PatternFill(fill_type="solid", start_color="FFF2CC", end_color="FFF2CC"),
    "Probable": PatternFill(fill_type="solid", start_color="FCE5CD", end_color="FCE5CD"),
    "Mismatch": PatternFill(fill_type="solid", start_color="F4CCCC", end_color="F4CCCC"),
    "In Books, Not in 2B": PatternFill(fill_type="solid", start_color="F8D7DA", end_color="F8D7DA"),
    "In 2B, Not in Books": PatternFill(fill_type="solid", start_color="D1ECF1", end_color="D1ECF1"),
}
TITLE_FONT = Font(bold=True, color="FFFFFF", size=12)
SUBTITLE_FONT = Font(color="CCCCCC", size=9)
HEADER_FONT = Font(bold=True, color="FFFFFF", size=9)
HEADER_DARK_FONT = Font(bold=True, color="333333", size=9)
BODY_FONT = Font(size=9)
BODY_BOLD_FONT = Font(bold=True, size=9)
GSTIN_FONT = Font(size=9, color="1A237E")
RISK_FONT = Font(bold=True, color="B71C1C", size=10)
TOTAL_FONT = Font(bold=True, color="1A237E", size=10)
BLANK = '""'
PARTYWISE_SHEET_NAME = "Partywise"
PARTYWISE_HEADERS = (
    "#",
    "Party GSTIN",
    "Party Name",
    "Books Tax (\u20b9)",
    "2B Tax (\u20b9)",
    "Diff (\u20b9)",
    "Exact",
    "Strong",
    "Probable",
    "Mismatch",
    "Not in 2B",
    "Not in Books",
    "Count",
    "At Risk (\u20b9)",
    "Action",
    "Match Key",
    "Match Mode",
    "RCM Count",
)
STATUS_COLUMNS = (
    (7, "Exact"),
    (8, "Strong"),
    (9, "Probable"),
    (10, "Mismatch"),
    (11, "In Books, Not in 2B"),
    (12, "In 2B, Not in Books"),
)
COUNT_COL = 13
AT_RISK_COL = 14
ACTION_COL = 15
HELPER_KEY_COL = 16
HELPER_MODE_COL = 17
HELPER_RCM_COUNT_COL = 18


def tax_formula(
    *,
    metric_headers: tuple[str, ...],
    key_header: str,
    name_header: str | None,
    headers: dict[str, str],
    source_max_row: int,
    criteria_row: int,
) -> str:
    return sumifs_tax_formula(
        metric_headers=metric_headers,
        key_header=key_header,
        name_header=name_header,
        headers=headers,
        source_max_row=source_max_row,
        criteria_row=criteria_row,
    )


def total_tax_metric_headers(headers: dict[str, str], prefix: str) -> tuple[str, ...]:
    total_header = f"{prefix} Total Tax"
    return (total_header,) if total_header in headers else tuple(
        f"{prefix} {head}" for head in ("IGST", "CGST", "SGST", "Cess") if f"{prefix} {head}" in headers
    )


def risk_tax_formula(*, headers: dict[str, str], source_max_row: int, books_name_header: str | None, portal_name_header: str | None, criteria_row: int) -> str:
    probable = tax_formula_by_status(total_tax_metric_headers(headers, "Books"), "Books GSTIN", books_name_header, "Probable", headers, source_max_row, criteria_row)
    books_only = tax_formula_by_status(total_tax_metric_headers(headers, "Books"), "Books GSTIN", books_name_header, "In Books, Not in 2B", headers, source_max_row, criteria_row)
    portal_only = tax_formula_by_status(total_tax_metric_headers(headers, "2B"), "2B GSTIN", portal_name_header, "In 2B, Not in Books", headers, source_max_row, criteria_row)
    rcm_mismatch = rcm_tax_formula_by_status("Mismatch", headers, source_max_row, portal_name_header, criteria_row)
    return f"={formula_expr(probable)}+{formula_expr(books_only)}+{formula_expr(portal_only)}+{formula_expr(rcm_mismatch)}"


def tax_formula_by_status(metric_headers: tuple[str, ...], key_header: str, name_header: str | None, status: str, headers: dict[str, str], source_max_row: int, criteria_row: int) -> str:
    return sumifs_tax_formula(
        metric_headers=metric_headers,
        key_header=key_header,
        name_header=name_header,
        headers=headers,
        source_max_row=source_max_row,
        criteria_row=criteria_row,
        status=status,
    )


def count_formula(*, status: str, headers: dict[str, str], source_max_row: int, key_header: str, name_header: str | None, criteria_row: int) -> str:
    return countifs_formula(
        key_header=key_header,
        name_header=name_header,
        status=status,
        headers=headers,
        source_max_row=source_max_row,
        criteria_row=criteria_row,
    )


def rcm_count_formula(*, headers: dict[str, str], source_max_row: int, portal_name_header: str | None, criteria_row: int) -> str:
    if "2B RCM" not in headers or "2B GSTIN" not in headers:
        return "=0"
    return countifs_formula(
        key_header="2B GSTIN",
        name_header=portal_name_header,
        status=None,
        headers=headers,
        source_max_row=source_max_row,
        criteria_row=criteria_row,
        extra_pairs=((range_ref(headers["2B RCM"], source_max_row), '"Y"'),),
    )


def rcm_tax_formula_by_status(status: str, headers: dict[str, str], source_max_row: int, portal_name_header: str | None, criteria_row: int) -> str:
    if "2B RCM" not in headers or "2B GSTIN" not in headers:
        return "=0"
    return sumifs_tax_formula(
        metric_headers=total_tax_metric_headers(headers, "2B"),
        key_header="2B GSTIN",
        name_header=portal_name_header,
        headers=headers,
        source_max_row=source_max_row,
        criteria_row=criteria_row,
        status=status,
        extra_pairs=((range_ref(headers["2B RCM"], source_max_row), '"Y"'),),
    )


def sumifs_tax_formula(
    *,
    metric_headers: tuple[str, ...],
    key_header: str,
    name_header: str | None,
    headers: dict[str, str],
    source_max_row: int,
    criteria_row: int,
    status: str | None = None,
    extra_pairs: tuple[tuple[str, str], ...] = (),
) -> str:
    if not metric_headers:
        return "=0"
    key_range = range_ref(headers[key_header], source_max_row)
    name_range = range_ref(headers[name_header], source_max_row) if name_header else ""
    status_pairs = (*criteria_pairs(headers, source_max_row, status), *extra_pairs)
    helper_key_ref = f"${get_column_letter(HELPER_KEY_COL)}{criteria_row}"
    helper_mode_ref = f"${get_column_letter(HELPER_MODE_COL)}{criteria_row}"
    gstin_expr = "+".join(
        sumifs(range_ref(headers[metric_header], source_max_row), (key_range, helper_key_ref), *status_pairs)
        for metric_header in metric_headers
    )
    name_expr = (
        "+".join(
            sumifs(
                range_ref(headers[metric_header], source_max_row),
                (name_range, helper_key_ref),
                (key_range, BLANK),
                *status_pairs,
            )
            for metric_header in metric_headers
        )
        if name_range
        else "0"
    )
    return f'=IF({helper_mode_ref}="GSTIN",{gstin_expr},{name_expr})'


def countifs_formula(
    *,
    key_header: str,
    name_header: str | None,
    status: str,
    headers: dict[str, str],
    source_max_row: int,
    criteria_row: int,
    extra_pairs: tuple[tuple[str, str], ...] = (),
) -> str:
    key_range = range_ref(headers[key_header], source_max_row)
    helper_key_ref = f"${get_column_letter(HELPER_KEY_COL)}{criteria_row}"
    helper_mode_ref = f"${get_column_letter(HELPER_MODE_COL)}{criteria_row}"
    status_pair = ((range_ref(headers["Match Status" if "Match Status" in headers else "Algo Tier"], source_max_row), f'"{status}"'),) if status else ()
    criteria = (*status_pair, *extra_pairs)
    gstin_expr = countifs((key_range, helper_key_ref), *criteria)
    name_expr = countifs(
        (range_ref(headers[name_header], source_max_row), helper_key_ref),
        (key_range, BLANK),
        *criteria,
    ) if name_header else "0"
    return f'=IF({helper_mode_ref}="GSTIN",{gstin_expr},{name_expr})'


def apply_status_dash_format(ws, row: int) -> None:
    for col in range(7, COUNT_COL + 1):
        ws.cell(row=row, column=col).number_format = "0;-0;-"


def criteria_pairs(headers: dict[str, str], source_max_row: int, status: str | None) -> tuple[tuple[str, str], ...]:
    if not status:
        return ()
    return ((range_ref(headers["Match Status" if "Match Status" in headers else "Algo Tier"], source_max_row), f'"{status}"'),)


def range_ref(column_letter: str, source_max_row: int) -> str:
    return f"'full_reco'!${column_letter}$2:${column_letter}${source_max_row}"


def column_letter_map(columns) -> dict[str, str]:
    return {str(column): get_column_letter(index) for index, column in enumerate(columns, start=1)}


def pick_first_present(headers: dict[str, str], options: tuple[str, ...]) -> str | None:
    for option in options:
        if option in headers:
            return option
    return None


def row_fill(risk_tax: float, index: int) -> PatternFill:
    if risk_tax > 10000:
        return ROW_RISK_HIGH_FILL
    if risk_tax > 0:
        return ROW_RISK_LOW_FILL
    return ROW_ALT_FILL if index % 2 == 0 else ROW_BASE_FILL


# (mismatch, probable, only in the first source, only in 2B, RCM); an empty RCM label adds no RCM action.
REVIEW_ACTIONS = ("Review Mismatch", "Review Probable", "Party follow-up", "Book pending", "Pay RCM")
LEGACY_ACTIONS = ("Resolve mismatch", "Verify probable", "Party follow-up", "Book pending", "Pay RCM")
# Annual 8A has no books; the Audit Note explains each one-sided document, and RCM is outside Table 8A ITC.
ANNUAL_8A_ACTIONS = ("Resolve mismatch", "Verify probable", "Not in 2B – see Audit Note", "Not in 8A – see Audit Note", "")


def action_formula(row: int, actions: tuple[str, ...] = REVIEW_ACTIONS) -> str:
    mismatch, probable, first_only, two_b_only, rcm = actions
    combined = (
        f'IF(J{row}>0," | {mismatch}","")&'
        f'IF(I{row}>0," | {probable}","")&'
        f'IF(K{row}>0," | {first_only}","")&'
        f'IF(L{row}>0," | {two_b_only}","")'
    )
    base_action = f'IF(SUM(I{row}:L{row})=0,"All matched",MID({combined},4,999))'
    if not rcm:
        return f"={base_action}"
    rcm_ref = f"{get_column_letter(HELPER_RCM_COUNT_COL)}{row}"
    return f'=IF({rcm_ref}>0,"{rcm} | "&{base_action},{base_action})'


def party_count_formula(row: int) -> str:
    return f"=SUM(G{row}:L{row})"


def match_key_formula(row: int) -> str:
    return f'=IF(B{row}<>"",B{row},C{row}&"")'


def match_mode_formula(row: int) -> str:
    return f'=IF(B{row}<>"","GSTIN","NAME")'


def sumifs(sum_range: str, *criteria_pairs_payload: tuple[str, str]) -> str:
    joined = ",".join(f"{range_ref_value},{criteria}" for range_ref_value, criteria in criteria_pairs_payload)
    return f"SUMIFS({sum_range},{joined})"


def countifs(*criteria_pairs_payload: tuple[str, str]) -> str:
    joined = ",".join(f"{range_ref_value},{criteria}" for range_ref_value, criteria in criteria_pairs_payload)
    return f"COUNTIFS({joined})"


def formula_expr(formula: str) -> str:
    return str(formula or "").lstrip("=")


def write_formula(ws, row: int, col: int, formula: str, *, fill: PatternFill, font: Font = BODY_FONT, number_format: str = "#,##0.00", alignment: Alignment = RIGHT) -> None:
    cell = ws.cell(row=row, column=col, value=formula)
    cell.font = font
    cell.fill = fill
    cell.alignment = alignment
    cell.border = BORDER
    cell.number_format = number_format


def write_value(ws, row: int, col: int, value, *, font: Font, fill: PatternFill, alignment: Alignment) -> None:
    cell = ws.cell(row=row, column=col, value=value)
    if cell.data_type == "f":
        cell.data_type = "s"
    cell.font = font
    cell.fill = fill
    cell.alignment = alignment
    cell.border = BORDER


def style_blank(ws, row: int, col: int, fill: PatternFill) -> None:
    write_value(ws, row, col, "", font=BODY_FONT, fill=fill, alignment=CENTER)


def to_number(value: object) -> float:
    try:
        if pd.isna(value):
            return 0.0
    except Exception:
        pass
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0
