from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Mapping

from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

from .styles import TABLE_STYLE_MEDIUM_9

_AMOUNT_HEADER = re.compile(
    r"\b(?:igst|cgst|sgst|cess|(?:taxable|taxbl)(?:\s+val(?:ue)?)?|"
    r"inv(?:oice)?\s+val(?:ue)?|document value|assessable value|total tax|tax head sum|"
    r"tax variance|amount difference|tax amount)(?: value)?$"
)


def amount_column_indices(headers: Iterable[object]) -> tuple[int, ...]:
    """Find amount columns in generated Reco tables with named monetary fields."""
    return tuple(
        index for index, header in enumerate(headers, start=1)
        if _AMOUNT_HEADER.search(re.sub(r"[._]+", " ", str(header).casefold()).strip())
    )


def amount_number_format(*, negative_format: str, negatives_in_red: str, base: str = "#,##0.00") -> str:
    negative = f"({base})" if negative_format == "brackets" else f'"−"{base}'
    color = "[Red]" if negatives_in_red == "on" else ""
    return f"{base};{color}{negative}"


def apply_amount_number_format(
    ws, columns: Iterable[int], number_format: str, *, start_row: int = 2, end_row: int | None = None,
) -> None:
    end_row = ws.max_row if end_row is None else end_row
    for column in columns:
        for row in range(start_row, end_row + 1):
            cell = ws.cell(row, column)
            if cell.value is not None and cell.data_type in {"n", "f"}:
                cell.number_format = number_format


@dataclass(frozen=True)
class TableSpec:
    name: str
    ref: str
    style_name: str = TABLE_STYLE_MEDIUM_9
    show_first_column: bool = False
    show_last_column: bool = False
    show_row_stripes: bool = True
    show_column_stripes: bool = False


@dataclass(frozen=True)
class CommentSpec:
    cell_ref: str
    text: str
    author: str = "System"


@dataclass(frozen=True)
class ValidationListSpec:
    range_ref: str
    allowed_values: tuple[str, ...]
    allow_blank: bool = True


def add_excel_table(ws, spec: TableSpec) -> None:
    table = Table(displayName=spec.name, ref=spec.ref)
    table.tableStyleInfo = TableStyleInfo(
        name=spec.style_name,
        showFirstColumn=spec.show_first_column,
        showLastColumn=spec.show_last_column,
        showRowStripes=spec.show_row_stripes,
        showColumnStripes=spec.show_column_stripes,
    )
    ws.add_table(table)


def add_comment(ws, spec: CommentSpec) -> None:
    ws[spec.cell_ref].comment = Comment(spec.text, spec.author)


def add_validation_list(ws, spec: ValidationListSpec) -> None:
    values = ",".join(str(value) for value in spec.allowed_values)
    validation = DataValidation(type="list", formula1=f'"{values}"', allow_blank=spec.allow_blank)
    validation.add(spec.range_ref)
    ws.add_data_validation(validation)


def add_full_row_font_rules(
    ws,
    *,
    start_row: int,
    end_row: int,
    end_column: int,
    column_index_by_name: dict,
    font_rules: list[tuple[str, str, object]],
    skip_negative_columns: tuple[int, ...] = (),
) -> None:
    if end_row < start_row or end_column < 1:
        return
    for col_name, target_val, font in font_rules:
        col_idx = column_index_by_name.get(col_name)
        if not col_idx:
            continue
        col_letter = get_column_letter(col_idx)
        data_range = f"A{start_row}:{get_column_letter(end_column)}{end_row}"
        formula = f'${col_letter}{start_row}="{target_val}"'
        if skip_negative_columns:
            amount_column = "OR(" + ",".join(f"COLUMN()={column}" for column in skip_negative_columns) + ")"
            current = f"A{start_row}"
            formula = f"AND({formula},NOT(AND(ISNUMBER({current}),{current}<0,{amount_column})))"
        ws.conditional_formatting.add(
            data_range,
            FormulaRule(formula=[f"={formula}"], font=font),
        )


def add_full_row_fill_rules(
    ws,
    *,
    start_row: int,
    end_row: int,
    end_column: int,
    status_column: int,
    fill_by_status: Mapping[str, PatternFill],
    scope: str = "row",
) -> None:
    if scope == "none" or end_row < start_row or end_column < 1:
        return
    status_column_letter = get_column_letter(status_column)
    first, last = (status_column_letter, status_column_letter) if scope == "column" else ("A", get_column_letter(end_column))
    data_range = f"{first}{start_row}:{last}{end_row}"
    for status_value, fill in fill_by_status.items():
        escaped = str(status_value).replace('"', '""')
        ws.conditional_formatting.add(
            data_range,
            FormulaRule(
                formula=[f'=${status_column_letter}{start_row}="{escaped}"'],
                fill=_conditional_rule_fill(fill),
            ),
        )


def _conditional_rule_fill(fill: PatternFill) -> PatternFill:
    """Encode a solid conditional-format fill in Excel's reliable DXF form.

    Normal cell fills use ``fgColor``.  Excel may ignore that encoding in a
    differential style (DXF), so full-row conditional rules must carry the
    visible colour in ``bgColor`` instead.  Keep this conversion at the
    conditional-format boundary so ordinary cell fills retain their existing
    appearance.
    """
    source_color = fill.fgColor
    if source_color.type != "rgb" or not source_color.rgb or source_color.rgb == "00000000":
        source_color = fill.bgColor
    return PatternFill(fill_type=fill.fill_type, bgColor=source_color.rgb)
