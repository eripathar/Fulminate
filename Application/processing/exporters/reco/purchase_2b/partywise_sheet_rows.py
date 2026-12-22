"""Row shaping and layout assembly for the purchase reco Partywise sheet."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from openpyxl.utils import get_column_letter

from .partywise_sheet_formulas import (
    ACTION_OK_FILL,
    ACTION_COL,
    AT_RISK_FILL,
    AT_RISK_COL,
    BODY_BOLD_FONT,
    BODY_FONT,
    CENTER,
    COUNT_COL,
    GSTIN_FONT,
    HEADER_DARK_FONT,
    HEADER_FILL,
    HEADER_FONT,
    HELPER_KEY_COL,
    HELPER_MODE_COL,
    HELPER_RCM_COUNT_COL,
    LEFT,
    ANNUAL_8A_ACTIONS,
    LEGACY_ACTIONS,
    PARTYWISE_HEADERS,
    RIGHT,
    REVIEW_ACTIONS,
    RISK_FONT,
    STATUS_COLUMNS,
    STATUS_FILLS,
    SUBTITLE_FONT,
    TITLE_FILL,
    TITLE_FONT,
    TOTAL_FILL,
    TOTAL_FONT,
    action_formula,
    apply_status_dash_format,
    column_letter_map,
    count_formula,
    match_key_formula,
    match_mode_formula,
    party_count_formula,
    pick_first_present,
    rcm_count_formula,
    risk_tax_formula,
    row_fill,
    style_blank,
    tax_formula,
    total_tax_metric_headers,
    to_number,
    write_formula,
    write_value,
)

RISK_STATUSES = ("Probable", "In Books, Not in 2B", "In 2B, Not in Books")
NORMALIZED_STATUS_MAP = {
    "exact": "Exact",
    "strong": "Strong",
    "probable": "Probable",
    "mismatch": "Mismatch",
    "in books, not in 2b": "In Books, Not in 2B",
    "in 2b, not in books": "In 2B, Not in Books",
}


@dataclass(frozen=True)
class PartywiseRow:
    gstin: str
    name: str
    books_tax: float
    two_b_tax: float
    risk_tax: float
    exact_count: int
    strong_count: int
    probable_count: int
    mismatch_count: int
    not_in_2b_count: int
    not_in_books_count: int
    rcm_count: int
    sort_name: str

    @property
    def total_count(self) -> int:
        return self.exact_count + self.strong_count + self.probable_count + self.mismatch_count + self.not_in_2b_count + self.not_in_books_count


def build_partywise_layout(ws, export_full_reco: pd.DataFrame, *, mode: str = "full_formulas", review_labels: bool = True,
                           annual_8a: bool = False) -> None:
    actions = ANNUAL_8A_ACTIONS if annual_8a else REVIEW_ACTIONS if review_labels else LEGACY_ACTIONS
    headers = column_letter_map(export_full_reco.columns)
    source_max_row = max(2, len(export_full_reco.index) + 1)
    parties = derive_partywise_rows(export_full_reco)
    books_name_header = pick_first_present(headers, ("Books Supplier Name", "Party Name"))
    two_b_name_header = pick_first_present(headers, ("2B Supplier Name", "Party Name"))

    ws._partywise_width_df = build_partywise_width_dataframe(parties, actions)  # type: ignore[attr-defined]

    ws.merge_cells("A1:R1")
    write_value(ws, 1, 1, "Partywise ITC Reconciliation Report  |  Sorted by Risk \u2193", font=TITLE_FONT, fill=TITLE_FILL, alignment=CENTER)
    ws.merge_cells("A2:R2")
    write_value(ws, 2, 1, "Source: full_reco sheet  |  At Risk = Probable + In Books Not in 2B + In 2B Not in Books + unmatched RCM", font=SUBTITLE_FONT, fill=TITLE_FILL, alignment=CENTER)

    for col, label in enumerate(PARTYWISE_HEADERS, start=1):
        fill = STATUS_FILLS[STATUS_COLUMNS[col - 7][1]] if 7 <= col <= 12 else HEADER_FILL
        font = HEADER_DARK_FONT if 7 <= col <= 12 else HEADER_FONT
        write_value(ws, 4, col, label, font=font, fill=fill, alignment=CENTER)

    data_start = 5
    for offset, party in enumerate(parties):
        row = data_start + offset
        current_fill = row_fill(party.risk_tax, offset)
        write_value(ws, row, 1, offset + 1, font=BODY_FONT, fill=current_fill, alignment=CENTER)
        write_value(ws, row, 2, party.gstin, font=GSTIN_FONT, fill=current_fill, alignment=LEFT)
        name = "Unidentified party" if mode == "static_values" and not (party.gstin or party.name) else party.name
        write_value(ws, row, 3, name, font=BODY_BOLD_FONT, fill=current_fill, alignment=LEFT)
        if mode == "static_values":
            write_value(ws, row, HELPER_KEY_COL, party.gstin or party.name, font=BODY_FONT, fill=current_fill, alignment=LEFT)
            write_value(ws, row, HELPER_MODE_COL, "GSTIN" if party.gstin else "NAME", font=BODY_FONT, fill=current_fill, alignment=CENTER)
            write_value(ws, row, HELPER_RCM_COUNT_COL, party.rcm_count, font=BODY_FONT, fill=current_fill, alignment=CENTER)
            write_value(ws, row, 4, party.books_tax, font=BODY_FONT, fill=current_fill, alignment=RIGHT)
            write_value(ws, row, 5, party.two_b_tax, font=BODY_FONT, fill=current_fill, alignment=RIGHT)
            write_value(ws, row, 6, round(party.books_tax - party.two_b_tax, 2), font=BODY_FONT, fill=current_fill, alignment=RIGHT)
            for col, value, status in (
                (7, party.exact_count, "Exact"),
                (8, party.strong_count, "Strong"),
                (9, party.probable_count, "Probable"),
                (10, party.mismatch_count, "Mismatch"),
                (11, party.not_in_2b_count, "In Books, Not in 2B"),
                (12, party.not_in_books_count, "In 2B, Not in Books"),
            ):
                write_value(ws, row, col, value, font=BODY_FONT, fill=STATUS_FILLS[status], alignment=CENTER)
                ws.cell(row=row, column=col).number_format = "0;-0;-"
            write_value(ws, row, COUNT_COL, party.total_count, font=BODY_FONT, fill=current_fill, alignment=CENTER)
            ws.cell(row=row, column=COUNT_COL).number_format = "0;-0;-"
            write_value(ws, row, AT_RISK_COL, party.risk_tax, font=RISK_FONT if party.risk_tax else BODY_FONT, fill=AT_RISK_FILL if party.risk_tax else current_fill, alignment=RIGHT)
            write_value(ws, row, ACTION_COL, build_static_action_text(party, actions), font=BODY_BOLD_FONT if party.risk_tax else BODY_FONT, fill=AT_RISK_FILL if party.risk_tax else ACTION_OK_FILL, alignment=LEFT)
        else:
            write_formula(ws, row, HELPER_KEY_COL, match_key_formula(row), fill=current_fill, alignment=LEFT, number_format="General")
            write_formula(ws, row, HELPER_MODE_COL, match_mode_formula(row), fill=current_fill, alignment=CENTER, number_format="General")
            write_formula(
                ws,
                row,
                HELPER_RCM_COUNT_COL,
                rcm_count_formula(headers=headers, source_max_row=source_max_row, portal_name_header=two_b_name_header, criteria_row=row),
                fill=current_fill,
                alignment=CENTER,
                number_format="0",
            )

            books_tax = tax_formula(
                metric_headers=total_tax_metric_headers(headers, "Books"),
                key_header="Books GSTIN",
                name_header=books_name_header,
                headers=headers,
                source_max_row=source_max_row,
                criteria_row=row,
            )
            two_b_tax = tax_formula(
                metric_headers=total_tax_metric_headers(headers, "2B"),
                key_header="2B GSTIN",
                name_header=two_b_name_header,
                headers=headers,
                source_max_row=source_max_row,
                criteria_row=row,
            )
            write_formula(ws, row, 4, books_tax, fill=current_fill)
            write_formula(ws, row, 5, two_b_tax, fill=current_fill)
            write_formula(ws, row, 6, f"=D{row}-E{row}", fill=current_fill)

            for col, status in STATUS_COLUMNS:
                count = count_formula(
                    status=status,
                    headers=headers,
                    source_max_row=source_max_row,
                    key_header="2B GSTIN" if status == "In 2B, Not in Books" else "Books GSTIN",
                    name_header=two_b_name_header if status == "In 2B, Not in Books" else books_name_header,
                    criteria_row=row,
                )
                write_formula(ws, row, col, count, fill=STATUS_FILLS[status], number_format="0", alignment=CENTER)
            write_formula(ws, row, COUNT_COL, party_count_formula(row), fill=current_fill, number_format="0", alignment=CENTER)
            apply_status_dash_format(ws, row)

            risk_formula = risk_tax_formula(
                headers=headers,
                source_max_row=source_max_row,
                books_name_header=books_name_header,
                portal_name_header=two_b_name_header,
                criteria_row=row,
            )
            write_formula(ws, row, AT_RISK_COL, risk_formula, fill=AT_RISK_FILL if party.risk_tax else current_fill, font=RISK_FONT if party.risk_tax else BODY_FONT)
            write_formula(ws, row, ACTION_COL, action_formula(row, actions), font=BODY_BOLD_FONT if party.risk_tax else BODY_FONT, fill=AT_RISK_FILL if party.risk_tax else ACTION_OK_FILL, number_format="General", alignment=LEFT)
        ws.row_dimensions[row].height = 18

    total_row = data_start + len(parties)
    style_blank(ws, total_row, 1, TOTAL_FILL)
    style_blank(ws, total_row, 2, TOTAL_FILL)
    write_value(ws, total_row, 3, "TOTAL", font=TOTAL_FONT, fill=TOTAL_FILL, alignment=CENTER)
    if mode == "static_values":
        for col, value in (
            (4, round(sum(party.books_tax for party in parties), 2)),
            (5, round(sum(party.two_b_tax for party in parties), 2)),
            (6, round(sum(party.books_tax - party.two_b_tax for party in parties), 2)),
            (COUNT_COL, sum(party.total_count for party in parties)),
            (AT_RISK_COL, round(sum(party.risk_tax for party in parties), 2)),
        ):
            write_value(ws, total_row, col, value, font=TOTAL_FONT, fill=TOTAL_FILL, alignment=RIGHT)
        ws.cell(row=total_row, column=COUNT_COL).number_format = "0;-0;-"
    else:
        for col in (4, 5, 6, COUNT_COL, AT_RISK_COL):
            write_formula(ws, total_row, col, f"=SUM({get_column_letter(col)}{data_start}:{get_column_letter(col)}{max(total_row - 1, data_start)})", fill=TOTAL_FILL, font=TOTAL_FONT)
        ws.cell(row=total_row, column=COUNT_COL).number_format = "0;-0;-"
    for col in range(7, 13):
        style_blank(ws, total_row, col, TOTAL_FILL)
    style_blank(ws, total_row, ACTION_COL, TOTAL_FILL)
    style_blank(ws, total_row, HELPER_KEY_COL, TOTAL_FILL)
    style_blank(ws, total_row, HELPER_MODE_COL, TOTAL_FILL)
    style_blank(ws, total_row, HELPER_RCM_COUNT_COL, TOTAL_FILL)
    ws.row_dimensions[total_row].height = 20
    ws.auto_filter.ref = f"A4:R{max(total_row - 1, 4)}"


def derive_partywise_rows(df: pd.DataFrame) -> list[PartywiseRow]:
    grouped: dict[tuple[str, str], PartywiseRow] = {}
    books_name_col = "Books Supplier Name" if "Books Supplier Name" in df.columns else "Party Name"
    portal_name_col = "2B Supplier Name" if "2B Supplier Name" in df.columns else "Party Name"
    for record in df.to_dict("records"):
        books_gstin = normalize_text_value(record.get("Books GSTIN"))
        portal_gstin = normalize_text_value(record.get("2B GSTIN"))
        books_name = normalize_text_value(record.get(books_name_col))
        portal_name = normalize_text_value(record.get(portal_name_col))
        if books_gstin and books_gstin.upper() == portal_gstin.upper():
            books_name = portal_name = normalize_text_value(record.get("Party Name")) or books_name or portal_name
        books_tax = total_tax_value(record, "Books")
        portal_tax = total_tax_value(record, "2B")
        status = normalize_algo_status(record.get("Match Status", record.get("Algo Tier")))
        rcm_flag = normalize_text_value(record.get("2B RCM")).upper() == "Y"
        portal_only = status == "In 2B, Not in Books"
        # full_reco can display a supplier name on the missing side of a source-only row.
        if portal_only:
            books_name = ""
        elif status == "In Books, Not in 2B":
            portal_name = ""
        books_risk = books_tax if status in RISK_STATUSES and not portal_only else 0.0
        portal_risk = portal_tax if portal_only or (rcm_flag and status == "Mismatch") else 0.0
        # Status counts follow the same source as the Partywise formulas.
        for gstin, name, books_delta, portal_delta, risk, status_count, rcm in (
            (books_gstin, books_name, books_tax, 0.0, books_risk, "" if portal_only else status, False),
            (portal_gstin, portal_name, 0.0, portal_tax, portal_risk, status if portal_only else "", rcm_flag),
        ):
            if not (gstin or name or books_delta or portal_delta or status_count or rcm):
                continue
            key = ("gstin", gstin.upper()) if gstin else ("name", name.casefold())
            current = grouped.get(key)
            name = name or (current.name if current else "")
            grouped[key] = PartywiseRow(
                gstin=gstin, name=name, sort_name=name.upper(),
                books_tax=round(books_delta + (current.books_tax if current else 0.0), 2),
                two_b_tax=round(portal_delta + (current.two_b_tax if current else 0.0), 2),
                risk_tax=round(risk + (current.risk_tax if current else 0.0), 2),
                exact_count=(current.exact_count if current else 0) + (status_count == "Exact"),
                strong_count=(current.strong_count if current else 0) + (status_count == "Strong"),
                probable_count=(current.probable_count if current else 0) + (status_count == "Probable"),
                mismatch_count=(current.mismatch_count if current else 0) + (status_count == "Mismatch"),
                not_in_2b_count=(current.not_in_2b_count if current else 0) + (status_count == "In Books, Not in 2B"),
                not_in_books_count=(current.not_in_books_count if current else 0) + (status_count == "In 2B, Not in Books"),
                rcm_count=(current.rcm_count if current else 0) + rcm,
            )
    return sorted(grouped.values(), key=lambda item: (-item.risk_tax, item.sort_name))


def normalize_algo_status(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    return NORMALIZED_STATUS_MAP.get(raw.lower(), raw)


def total_tax_value(record: dict[str, object], prefix: str) -> float:
    total_header = f"{prefix} Total Tax"
    if total_header in record and not pd.isna(record.get(total_header)):
        return to_number(record.get(total_header))
    return sum(to_number(record.get(f"{prefix} {head}")) for head in ("IGST", "CGST", "SGST", "Cess"))


def normalize_text_value(value: object) -> str:
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    return str(value or "").strip()


def build_partywise_width_dataframe(parties: list[PartywiseRow], actions: tuple[str, ...] = REVIEW_ACTIONS) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for index, party in enumerate(parties, start=1):
        rows.append(
            {
                "#": index,
                "Party GSTIN": party.gstin,
                "Party Name": party.name,
                "Books Tax (\u20b9)": f"{party.books_tax:,.2f}" if party.books_tax else "0.00",
                "2B Tax (\u20b9)": f"{party.two_b_tax:,.2f}" if party.two_b_tax else "0.00",
                "Diff (\u20b9)": f"{(party.books_tax - party.two_b_tax):,.2f}" if (party.books_tax or party.two_b_tax) else "0.00",
                "Exact": str(party.exact_count),
                "Strong": str(party.strong_count),
                "Probable": str(party.probable_count),
                "Mismatch": str(party.mismatch_count),
                "Not in 2B": str(party.not_in_2b_count),
                "Not in Books": str(party.not_in_books_count),
                "Count": str(party.total_count),
                "At Risk (\u20b9)": f"{party.risk_tax:,.2f}" if party.risk_tax else "0.00",
                "Action": build_static_action_text(party, actions),
                "Match Key": party.gstin or party.name,
                "Match Mode": "GSTIN" if party.gstin else "NAME",
                "RCM Count": str(party.rcm_count),
            }
        )
    if not rows:
        rows.append({header: "" for header in PARTYWISE_HEADERS})
    return pd.DataFrame(rows, columns=list(PARTYWISE_HEADERS))


def build_static_action_text(party: PartywiseRow, labels: tuple[str, ...] = REVIEW_ACTIONS) -> str:
    mismatch, probable, first_only, two_b_only, rcm = labels
    actions: list[str] = []
    if rcm and party.rcm_count > 0:
        actions.append(rcm)
    if party.mismatch_count > 0:
        actions.append(mismatch)
    if party.probable_count > 0:
        actions.append(probable)
    if party.not_in_2b_count > 0:
        actions.append(first_only)
    if party.not_in_books_count > 0:
        actions.append(two_b_only)
    if rcm and party.rcm_count > 0 and len(actions) == 1:
        actions.append("All matched")
    return " | ".join(actions) if actions else "All matched"
