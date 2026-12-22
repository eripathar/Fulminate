"""Workbook and progress labels for Random Reco outputs."""

from __future__ import annotations
from Application.excel_metadata import save_export
from Application.processing.clients.identity import ClientIdentity
from Application.processing.exporters.reco.summary_header import write_reco_summary_header

from pathlib import Path
from typing import Callable

from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.utils import quote_sheetname
from Application.processing.exporters.reco.purchase_2b.partywise_sheet_formulas import ACTION_COL, PARTYWISE_SHEET_NAME
from Application.processing.source_files.xlsx_workbook import WorkbookValidationError
from Application.processing.reco.purchase_2b.trace_formatter import DISPLAY_TIER_BOOKS_ONLY, DISPLAY_TIER_TWO_B_ONLY

_CELL_REPLACEMENTS = {
    "In Books, Not in 2B": "{anchor_only}", "In 2B, Not in Books": "{satellite_only}",
    "In Books Not in 2B": "{anchor_only_no_comma}", "In 2B Not in Books": "{satellite_only_no_comma}",
    "in books, not in 2B": "{anchor_only_lower}", "in 2B, not in books": "{satellite_only_lower}",
    "ITC as per Books": "ITC as per {anchor_label}", "ITC as per 2B": "ITC as per {satellite_label}",
    "RCM payable as per 2B": "RCM payable as per {satellite_label}",
    "ITC unavailable as per 2B (beta)": "ITC unavailable as per {satellite_label} (beta)",
    "No accepted 2B candidate": "No accepted {satellite_label} candidate", "No accepted books candidate": "No accepted {anchor_label} candidate",
    "Books Tax": "{anchor_label} Tax", "2B Tax": "{satellite_label} Tax", "Not in 2B": "Not in {satellite_label}", "Not in Books": "Not in {anchor_label}",
}
_STATUS_HEADERS = {"Algo Tier", "Match Status", "Status", "Status Detail"}


def apply_random_labels_to_workbook(
    out_path: Path,
    *,
    anchor_label: str,
    satellite_label: str,
    satellite_sheet_name: str | None = None,
    progress_callback: Callable[[str], None] | None = None,
    expected_sheets: set[str] | None = None,
    summary_client: ClientIdentity | None = None,
) -> None:
    if progress_callback:
        progress_callback("Opening workbook for relabelling")
    workbook = load_workbook(out_path, rich_text=True)
    if expected_sheets is not None and not {"books", "2b_conso"}.issubset(workbook.sheetnames):
        workbook.close()
        raise WorkbookValidationError("The output workbook is missing a comparison source worksheet.")
    if progress_callback:
        progress_callback("Relabelling workbook sheets")
    anchor_sheet_name, satellite_sheet_name = relabel_open_workbook(
        workbook, anchor_label=anchor_label, satellite_label=satellite_label, satellite_sheet_name=satellite_sheet_name,
        summary_client=summary_client,
    )
    if progress_callback:
        progress_callback("Saving relabelled workbook")
    save_export(workbook, out_path, 'reco', previous=out_path)
    workbook.close()
    if expected_sheets is not None:
        expected_sheets.difference_update(("books", "2b_conso"))
        expected_sheets.update((anchor_sheet_name, satellite_sheet_name))


def relabel_open_workbook(
    workbook, *, anchor_label: str, satellite_label: str, satellite_sheet_name: str | None = None,
    sheets: set[str] | None = None, summary_client: ClientIdentity | None = None,
) -> tuple[str, str]:
    """Relabel an open workbook; return the anchor and satellite sheet names.

    ``sheets`` limits the text changes to the comparison's own sheets (their names before relabelling), so a
    workbook that also holds other sheets, such as the GSTR-9 working paper, keeps their wording."""
    scoped = None if sheets is None else {id(workbook[name]) for name in sheets if name in workbook.sheetnames}
    summary_sheet = workbook["Summary"] if "Summary" in workbook.sheetnames else None
    partywise_sheet = workbook[PARTYWISE_SHEET_NAME] if PARTYWISE_SHEET_NAME in workbook.sheetnames else None
    anchor_sheet_name = _sheet_name(anchor_label)
    # The sheet may be named apart from the label (annual: "2B Conso" holds the "2B" rows).
    satellite_sheet_name = _unique_sheet_name(_sheet_name(satellite_sheet_name or satellite_label), taken={anchor_sheet_name})
    if "books" in workbook.sheetnames:
        anchor_sheet_name = _rename_sheet(workbook, "books", anchor_sheet_name)
    if "2b_conso" in workbook.sheetnames:
        satellite_sheet_name = _rename_sheet(workbook, "2b_conso", satellite_sheet_name)

    full_sheet = workbook["full_reco"] if "full_reco" in workbook.sheetnames else None
    if full_sheet is not None:
        for column in range(1, full_sheet.max_column + 1):
            value = str(full_sheet.cell(row=1, column=column).value or "").strip()
            if value == "Books_S.No.":
                full_sheet.cell(row=1, column=column).value = "Reference"
            elif value.startswith("Books "):
                full_sheet.cell(row=1, column=column).value = value.replace("Books ", f"{anchor_label} ", 1)
            elif value.startswith("2B "):
                full_sheet.cell(row=1, column=column).value = value.replace("2B ", f"{satellite_label} ", 1)

    replacements = _replacement_values(anchor_label, satellite_label, anchor_sheet_name, satellite_sheet_name)
    variance_labels = {"Books": anchor_label, "2B": satellite_label}
    if full_sheet is not None:
        status_literals = {
            f'="{status}"': '="' + replacements[status].replace('"', '""') + '"'
            for status in (DISPLAY_TIER_BOOKS_ONLY, DISPLAY_TIER_TWO_B_ONLY)
        }
        for conditional_format in full_sheet.conditional_formatting:
            for rule in conditional_format.rules:
                for index, formula in enumerate(rule.formula):
                    prefix, separator, literal = formula.rpartition('="')
                    if separator + literal in status_literals:
                        rule.formula[index] = prefix + status_literals[separator + literal]
    for sheet in workbook.worksheets:
        if scoped is not None and id(sheet) not in scoped:
            continue
        headers = {cell.column: cell.value for cell in sheet[1]}
        for row_index, row in enumerate(sheet.iter_rows(), start=1):
            for cell in row:
                if not isinstance(cell.value, (str, CellRichText)):
                    continue
                header = headers.get(cell.column)
                variance = sheet is full_sheet and row_index > 1 and header == "Variances"
                if isinstance(cell.value, CellRichText):
                    if variance:
                        at_line_start = True
                        for index, part in enumerate(cell.value):
                            value = part.text if isinstance(part, TextBlock) else part
                            for prefix, label in (("Books: ", anchor_label), ("2B:    ", satellite_label)):
                                if at_line_start and value.startswith(prefix):
                                    value = label + value[len(prefix.rstrip(": ")):]
                                    break
                            at_line_start = value.endswith("\n")
                            if isinstance(part, TextBlock):
                                part.text = value
                            else:
                                cell.value[index] = value
                    continue
                if row_index == 1 and sheet.title == anchor_sheet_name and cell.value == "Books S.No.":
                    cell.value = "Reference"
                    continue
                if variance:
                    lines = [line.partition(":") for line in cell.value.split("\n")]
                    relabelled = "\n".join(
                        variance_labels.get(label, label) + separator + rest if separator else label
                        for label, separator, rest in lines
                    )
                elif (
                    cell.data_type == "f" or sheet is summary_sheet or (row_index == 1 and sheet is not full_sheet)
                    or (sheet is partywise_sheet and (row_index <= 4 or cell.column == ACTION_COL))
                    or (sheet is not partywise_sheet and header in _STATUS_HEADERS)
                ):
                    relabelled = _replace_once(cell.value, replacements)
                else:
                    continue
                if relabelled != cell.value:
                    literal = cell.data_type != "f"
                    cell.value = relabelled
                    if literal:
                        cell.data_type = "s"
    if summary_client is not None:
        summary = workbook["Summary"]
        write_reco_summary_header(summary, summary_client, (), columns=summary.max_column,
                                  context=f"Sources: {anchor_label} vs {satellite_label}")
    return anchor_sheet_name, satellite_sheet_name


def random_reco_progress_adapter(callback: Callable[[str], None] | None, *, anchor_label: str, satellite_label: str) -> Callable[[str], None] | None:
    if callback is None:
        return None

    replacements = {
        "2B Purchase Reco V2": "Random Reco", "Purchase Reco Export": "Random Reco Export", "Purchase Reco": "Random Reco",
        "purchase_rows=": f"{anchor_label} rows=", "2b_rows=": f"{satellite_label} rows=",
        "write 2b_conso": f"write {satellite_label}", "write books": f"write {anchor_label}",
        "finalize 2b_conso layout": f"finalize {satellite_label} layout", "finalize books layout": f"finalize {anchor_label} layout",
        "2b_conso": satellite_label, "books": anchor_label, "source=manual_random_reco": "source=random_reco", "for algo": "for matching",
    }
    return lambda message: callback(_replace_once(str(message), replacements))


def _replacement_values(anchor_label: str, satellite_label: str, anchor_sheet_name: str, satellite_sheet_name: str) -> dict[str, str]:
    values = {key: value.format(anchor_label=anchor_label, satellite_label=satellite_label, anchor_only=f"In {anchor_label}, Not in {satellite_label}", satellite_only=f"In {satellite_label}, Not in {anchor_label}", anchor_only_no_comma=f"In {anchor_label} Not in {satellite_label}", satellite_only_no_comma=f"In {satellite_label} Not in {anchor_label}", anchor_only_lower=f"in {anchor_label}, not in {satellite_label}", satellite_only_lower=f"in {satellite_label}, not in {anchor_label}") for key, value in _CELL_REPLACEMENTS.items()}
    return {**values, "Books:": f"{anchor_label}:", "\n2B:": f"\n{satellite_label}:", "(Books:": f"({anchor_label}:", "| 2B:": f"| {satellite_label}:", "Books ": f"{anchor_label} ", "2B ": f"{satellite_label} ", "books!": f"{quote_sheetname(anchor_sheet_name)}!", "'books'!": f"{quote_sheetname(anchor_sheet_name)}!", "2b_conso!": f"{quote_sheetname(satellite_sheet_name)}!", "'2b_conso'!": f"{quote_sheetname(satellite_sheet_name)}!"}


def _replace_once(text: str, replacements: dict[str, str]) -> str:
    placeholders = []
    for index, (original, replacement) in enumerate(replacements.items()):
        token = f"\ue000{index}\ue001"
        if original in text:
            text = text.replace(original, token)
            placeholders.append((token, replacement))
    for token, replacement in placeholders:
        text = text.replace(token, replacement)
    return text


def _sheet_name(label: str) -> str:
    return ("".join(char if char not in '[]:*?/\\' else "_" for char in label).strip() or "Sheet")[:31]


def _unique_sheet_name(name: str, *, taken: set[str]) -> str:
    taken_lower = {item.lower() for item in taken}
    if name.lower() not in taken_lower:
        return name
    for index in range(2, 100):
        suffix = f"_{index}"
        candidate = f"{name[:max(1, 31 - len(suffix))]}{suffix}"
        if candidate.lower() not in taken_lower:
            return candidate
    return f"{name[:28]}_99"


def _rename_sheet(workbook, current_name: str, target_name: str) -> str:
    sheet = workbook[current_name]
    taken = {name for name in workbook.sheetnames if name != current_name}
    final_name = _unique_sheet_name(target_name, taken=taken)
    if sheet.title.lower() == final_name.lower() and sheet.title != final_name:
        sheet.title = _unique_sheet_name("__tmp_random_label__", taken=taken)
    sheet.title = final_name
    return sheet.title


__all__ = ["apply_random_labels_to_workbook", "random_reco_progress_adapter", "relabel_open_workbook"]
