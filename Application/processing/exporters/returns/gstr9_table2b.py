"""GSTR-2B Conso and the Table 8A vs GSTR-2B ITC comparison in the standalone GSTR-9 working paper.

The step post-processes the generated (temporary) working paper after the optional 8A step. The 2B rows use
the same amendment projection as GSTR 2B Conso; each row carries the Table 8A Audit Note, and the comparison
reuses the annual 8A reconciliation's SUMIFS section. A comparison made without every 2B month never reads
MATCH: its result says INCOMPLETE 2B.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping, Sequence

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font

from Application.excel_metadata import save_export
# gstr9_table8a loads the 8A package before table8A_excel; keep it ahead of the comparison import.
from Application.processing.exporters.returns.gstr9_table8a import (
    _AMOUNT_FORMAT, _CHECK_COLUMN, _PDF, _TEMPLATE, AMENDMENTS_SHEET, CHECK_SHEET, CONSO_SHEET as EIGHT_A_CONSO, _style,
    _total_formulas,
)
from Application.processing.exporters.returns.gstr2b_amendments import project_amendments
from Application.processing.exporters.returns.shared import (
    GSTR2B_AMENDMENT_COLUMNS, GSTR2B_CONSO_FRONT_COLS, append_amendment_columns,
)
from Application.processing.reco.annual_8a_2b.adapter import TAX_HEADS, UNVERIFIED_NOTE_SIGN
from Application.processing.reco.annual_8a_2b.itc_comparison import (
    ITC_COMPARISON_ROWS, STATUS_MATCH, STATUS_MISMATCH, STATUS_UNAVAILABLE, compare_8a_2b_itc, two_b_audit_note, write_itc_comparison,
)

FY = "2025-26"
TWO_B_SHEET, COMPARISON_SHEET = "2B Conso", "8A vs 2B"
IMS_COLUMN = "nt.itcRedReq"
INCOMPLETE = "INCOMPLETE 2B"
_FIRST_ROW = 4  # comparison block: header, 8A, 2B, IMS, 2B after IMS, difference, result
_IMS_ROW, _RESULT_ROW = _FIRST_ROW + 3, _FIRST_ROW + ITC_COMPARISON_ROWS - 1
_AMOUNT_COLUMNS = ("Taxable value", *TAX_HEADS, "Invoice Value")
_TEXT_COLUMNS = ("Period", "type", "Supplier GSTIN", "Invoice number", "Document type", "ITC Available", "RCM")
# The full 8A vs 2B reco's sheets in the paper: its Summary, full_reco and the 2B side of its Amendments.
RECO_SHEETS, RECO_AMENDMENTS = (COMPARISON_SHEET, "full_reco"), "2B Amendments"
_RECO_OWN = {"Summary", "full_reco", "2b_conso", "books", "Amendments"}  # the shared writer's names
_SHEET_REFERENCE = re.compile(r"(?:'((?:[^']|'')+)'|\b([A-Za-z_][A-Za-z0-9_.]*))!")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class Table2BWorkbookError(ValueError):
    """The working paper or the 2B step's result is not in the expected shape."""


@dataclass(frozen=True)
class Table2BOutcome:
    months: int
    missing: tuple[str, ...]
    status: str  # match | mismatch | provisional | incomplete | unavailable | no_8a

    def as_response(self) -> dict:
        return {"months": self.months, "missing": list(self.missing), "status": self.status}


def period_segments(selected: Sequence[str], window: Sequence[str]) -> str:
    """`Jun 2025`, `Apr 2025, May 2025`, `Jun 2025 to Aug 2025`, in window order."""
    order = {period: index for index, period in enumerate(window)}
    runs: list[list[str]] = []
    for period in sorted(selected, key=order.__getitem__):
        if runs and order[period] == order[runs[-1][-1]] + 1:
            runs[-1].append(period)
        else:
            runs.append([period])
    label = lambda period: f"{_MONTHS[int(period[:2]) - 1]} {period[2:]}"
    return ", ".join(f"{label(run[0])} to {label(run[-1])}" if len(run) > 2 else ", ".join(map(label, run)) for run in runs)


def two_b_conso_frame(rows: Sequence[Mapping[str, object]], periods: Sequence[str]) -> pd.DataFrame:
    """GSTR 2B Conso columns and amendment projection, with the Table 8A Audit Note first."""
    projection = project_amendments(rows, amendment_mode="final", searched_periods=periods)
    frame = pd.DataFrame(projection.conso_rows)
    front = ["type" if column == "source" else column for column in GSTR2B_CONSO_FRONT_COLS
             if column not in GSTR2B_AMENDMENT_COLUMNS]
    if frame.empty:
        frame = pd.DataFrame(columns=front)
    extra = sorted((column for column in frame if column not in front and column not in GSTR2B_AMENDMENT_COLUMNS
                    and not str(column).startswith("_")), key=lambda column: str(column).lower())
    display = append_amendment_columns(frame.reindex(columns=front + extra), frame, hide_empty=True)
    display.insert(0, "Audit Note", [two_b_audit_note(row, FY) for row in frame.to_dict("records")])
    return display


def add_table2b(path: Path, rows: Sequence[Mapping[str, object]], *, periods: Sequence[str], missing: Sequence[str],
                eight_a_rows: Sequence[Mapping[str, object]] | None) -> Table2BOutcome:
    """Fill the paper's reserved 2B Conso sheet (and add 8A vs 2B after the 8A sheets when 8A was added).

    The paper at ``path`` is replaced only after validation passes."""
    path = Path(path)
    frame = two_b_conso_frame(rows, periods)
    book = load_workbook(path, rich_text=True)
    try:
        base = list(book.sheetnames)
        if TWO_B_SHEET not in base or (eight_a_rows is not None and EIGHT_A_CONSO not in base):
            raise Table2BWorkbookError("The working paper has no place for the GSTR-2B sheets.")
        # The placeholder holds only a note; the data takes its place in the same position.
        conso_index = base.index(TWO_B_SHEET)
        del book[TWO_B_SHEET]
        two_b = _write_conso(book, frame, conso_index)
        expected = list(base)
        status, result = "no_8a", None
        if eight_a_rows is not None:
            position = base.index(AMENDMENTS_SHEET if AMENDMENTS_SHEET in base else EIGHT_A_CONSO) + 1
            comparison = compare_8a_2b_itc(eight_a_rows, frame)
            available = comparison["eight_a"] is not None
            sign_review = any(row.get(UNVERIFIED_NOTE_SIGN) for row in eight_a_rows)
            coverage = _coverage(periods, missing)
            if sign_review:
                status, result = "provisional", "PROVISIONAL - SIGN REVIEW"
                if missing:
                    result += f" AND {INCOMPLETE}"
            elif not available:
                status, result = "unavailable", STATUS_UNAVAILABLE
            elif missing:
                status, result = "incomplete", INCOMPLETE
            else:
                status = {STATUS_MATCH: "match", STATUS_MISMATCH: "mismatch"}[comparison["status"]]
                result = "=IF("
            _write_comparison(book, book[EIGHT_A_CONSO], two_b, position, available=available, coverage=coverage,
                              ims_known=IMS_COLUMN in frame, result_label=result if status in {"provisional", "incomplete"} else None)
            expected.insert(position, COMPARISON_SHEET)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as stream:
            staged = Path(stream.name)
        try:
            save_export(book, staged, "annual", previous=path)
            validate_table2b_result(staged, expected, len(frame), result=result)
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
        return Table2BOutcome(len(periods) - len(missing), tuple(missing), status)
    finally:
        book.close()


def add_table2b_reco(path: Path, reco, *, periods: Sequence[str], missing: Sequence[str], identity=None) -> Table2BOutcome:
    """Write the annual 8A vs 2B reco's sheets straight into the paper, after the 8A step added 8A Conso with
    the same reco's annotations: 8A vs 2B (its Summary), full_reco, 2B Conso and 2B Amendments.

    The sheets are written into a staged copy in one pass and the paper at ``path`` is replaced only after
    validation passes; any failure leaves the paper as it was, for the simple comparison."""
    from Application.excel_metadata import excel_writer
    from Application.processing.exporters.reco.purchase_2b.workbook import write_purchase_sheets
    from Application.processing.reco.annual_8a_2b.service import _ITC_COMPARISON_ROW, annual_summary_sections
    from Application.processing.reco.random_reco.workbook_labels import relabel_open_workbook
    path = Path(path)
    payload = replace(
        reco.payload, partywise_reco_mode="do_not_create", unmatched_sheets_mode="none", include_source_only_sheets=False,
        validation_rows=None, missing_coverage_periods=(),
        # 8A Amendments already holds the 8A side.
        amendment_audit_rows=[row for row in reco.payload.amendment_audit_rows or () if str(row.get("Notes") or "").startswith("2B:")],
    )
    coverage = _coverage(periods, missing)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as stream:
        staged = Path(stream.name)
    try:
        shutil.copyfile(path, staged)
        writer = excel_writer(staged, "annual", metadata={"previous": path}, engine="openpyxl", mode="a",
                              engine_kwargs={"rich_text": True}, date_format="DD-MM-YYYY", datetime_format="DD-MM-YYYY")
        try:
            book = writer.book
            base = list(book.sheetnames)
            if TWO_B_SHEET not in base or EIGHT_A_CONSO not in base or _RECO_OWN & set(base):
                raise Table2BWorkbookError("The working paper has no place for the GSTR-2B sheets.")
            active = book.active.title
            del book[TWO_B_SHEET]  # the placeholder; the reco's 2B sheet takes its place
            write_purchase_sheets(writer, payload, periods=periods)
            relabel_open_workbook(book, anchor_label="8A", satellite_label="2B", satellite_sheet_name=TWO_B_SHEET,
                                  sheets=_RECO_OWN)
            conso = book[EIGHT_A_CONSO]
            links = ([f"='{CHECK_SHEET}'!{_CHECK_COLUMN[head]}{_PDF}" for head in TAX_HEADS]
                     if CHECK_SHEET in book.sheetnames and _total_formulas(conso) else None)
            annual_summary_sections(
                book, reco.eight_a, identity=identity, excel_formatting=payload.excel_formatting,
                annotations=reco.annotations, itc_comparison=reco.itc_comparison, existing_conso=conso,
                context=f"Financial year {FY} · {coverage}", portal_links=links,
            )
            summary = book["Summary"]
            summary.title = COMPARISON_SHEET
            if "Amendments" in book.sheetnames:
                book["Amendments"].title = RECO_AMENDMENTS
            position = base.index(AMENDMENTS_SHEET if AMENDMENTS_SHEET in base else EIGHT_A_CONSO) + 1
            added = [*RECO_SHEETS, *([RECO_AMENDMENTS] if RECO_AMENDMENTS in book.sheetnames else [])]
            expected = base[:position] + added + base[position:]
            if sorted(book.sheetnames) != sorted(expected):
                raise Table2BWorkbookError("The GSTR-2B step produced an unexpected workbook: extra sheets.")
            book._sheets = [book[name] for name in expected]
            book.active = expected.index(active)
            for sheet in book.worksheets:
                sheet.sheet_view.tabSelected = sheet.title == active
            available = reco.itc_comparison.get("eight_a") is not None
            result_row = _ITC_COMPARISON_ROW + ITC_COMPARISON_ROWS - 1
            if available and missing:
                summary.cell(result_row, 2, INCOMPLETE)
            if IMS_COLUMN not in {cell.value for cell in book[TWO_B_SHEET][1]}:
                cell = summary.cell(_ITC_COMPARISON_ROW + 3, 1)
                cell.value = f"{cell.value} (no IMS flag in the 2B files; taken as nil)"
            writer.close()
        finally:
            if getattr(writer, "_handles", None) is not None and not writer._handles.handle.closed:
                writer.close()
        status = ("unavailable" if not available else "incomplete" if missing
                  else {STATUS_MATCH: "match", STATUS_MISMATCH: "mismatch"}[reco.itc_comparison["status"]])
        result = STATUS_UNAVAILABLE if not available else INCOMPLETE if missing else "=IF("
        validate_table2b_result(staged, expected, len(payload.two_b_conso), result=result, result_row=result_row,
                                literal_sheets=(TWO_B_SHEET, "full_reco"))
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)
    return Table2BOutcome(len(periods) - len(missing), tuple(missing), status)


def validate_table2b_result(path: Path, sheets: list[str], rows: int, *, result: str | None,
                            result_row: int = _RESULT_ROW, literal_sheets: Sequence[str] = (TWO_B_SHEET,)) -> None:
    """Re-read the saved workbook: layout, literal text, numeric tax heads, resolvable sheet references, unique
    table names and an honest result cell."""
    book = load_workbook(path)
    try:
        def require(condition: bool, what: str) -> None:
            if not condition:
                raise Table2BWorkbookError(f"The GSTR-2B step produced an unexpected workbook: {what}.")
        require(book.sheetnames == sheets, "sheet order")
        conso = book[TWO_B_SHEET]
        require(conso.max_row - 1 == rows, "2B Conso row count")
        for name in literal_sheets:
            require(all(cell.data_type != "f" for line in book[name].iter_rows() for cell in line), f"formula text in {name}")
        headers = {cell.value: cell.column for cell in conso[1]}
        require(all(head in headers for head in ("Audit Note", *TAX_HEADS)), "2B Conso columns")
        require(all(isinstance(conso.cell(row, headers[head]).value, (int, float, type(None)))
                    for head in TAX_HEADS for row in range(2, conso.max_row + 1)), "2B tax amounts are not numbers")
        names = {name.lower() for name in book.sheetnames}
        for sheet in book.worksheets:
            for line in sheet.iter_rows():
                for cell in line:
                    if cell.data_type == "f":
                        # String literals ("Books: ", "Check!") are not references.
                        for quoted, bare in _SHEET_REFERENCE.findall(re.sub(r'"[^"]*"', '""', str(cell.value))):
                            require((quoted.replace("''", "'") if quoted else bare).lower() in names,
                                    f"a formula on {sheet.title} reads a missing sheet")
        tables = [table for sheet in book.worksheets for table in sheet.tables]
        require(len({table.lower() for table in tables}) == len(tables), "table names repeat")
        if result is not None:
            # The formula may read MATCH only when every 2B month was used.
            require(str(book[COMPARISON_SHEET].cell(result_row, 2).value).startswith(result), "8A vs 2B result")
    finally:
        book.close()


def _coverage(periods: Sequence[str], missing: Sequence[str]) -> str:
    window = f"{period_segments(periods[:1], periods)} to {period_segments(periods[-1:], periods)}"
    note = f"GSTR-2B months used: {len(periods) - len(missing)} of {len(periods)} ({window})."
    if missing:
        note += f" Not used: {period_segments(missing, periods)}. The comparison is incomplete."
    return note


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or (isinstance(value, str) and not value.strip())


def _write_conso(book, frame: pd.DataFrame, position: int):
    sheet = book.create_sheet(TWO_B_SHEET, index=position)
    sheet.append([str(column) for column in frame.columns])  # extra headers are JSON keys from the file
    for values in frame.itertuples(index=False):
        sheet.append([None if _blank(value) else str(value) if isinstance(value, (dict, list, tuple)) else value
                      for value in values])
    for line in sheet.iter_rows():
        for cell in line:
            if cell.data_type == "f":  # source text, never a formula
                cell.data_type = "s"
    columns = {cell.value: cell.column for cell in sheet[1]}
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for name, number_format in [*((name, _AMOUNT_FORMAT) for name in _AMOUNT_COLUMNS), *((name, "@") for name in _TEXT_COLUMNS)]:
        if name in columns:
            for row in range(2, sheet.max_row + 1):
                sheet.cell(row, columns[name]).number_format = number_format
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for name, width in (("Audit Note", 26), ("Supplier name", 36), ("Supplier GSTIN", 18), ("Invoice number", 18)):
        if name in columns:
            sheet.column_dimensions[sheet.cell(1, columns[name]).column_letter].width = width
    return sheet


def _write_comparison(book, eight_a_conso, two_b, position: int, *, available: bool, coverage: str,
                      ims_known: bool, result_label: str | None) -> None:
    sheet = book.create_sheet(COMPARISON_SHEET, index=position)
    sheet["A1"] = "Table 8A vs GSTR-2B ITC"
    sheet["A1"].font = Font(bold=True, size=12)
    sheet["A2"] = coverage
    sheet["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    sheet.merge_cells("A2:G2")
    sheet.row_dimensions[2].height = 30
    sheet.sheet_view.showGridLines = False
    # The shared writer copies styles from template rows: header, result, body.
    for kind in range(3):
        _style(sheet, _TEMPLATE + kind, _TEMPLATE + kind, template=_TEMPLATE + kind, amount_format=_AMOUNT_FORMAT)
    write_itc_comparison(sheet, eight_a_conso, two_b, _FIRST_ROW, available=available, comparison_row=_TEMPLATE,
                         amount_format=_AMOUNT_FORMAT)
    sheet.delete_rows(_TEMPLATE, 3)
    if result_label:
        sheet.cell(_RESULT_ROW, 2, result_label)
    if not ims_known:
        cell = sheet.cell(_IMS_ROW, 1)
        cell.value = f"{cell.value} (no IMS flag in the 2B files; taken as nil)"
    for column, width in zip("ABCDEFG", (52, 14, 16, 16, 16, 16, 16)):
        sheet.column_dimensions[column].width = width
