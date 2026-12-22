from __future__ import annotations

import pandas as pd
from openpyxl.cell import Cell

from .backend import BackendName, ResolvedExportBackend, resolve_export_backend
from .capabilities import BackendFeature, BackendResolutionPolicy
from .features import TableSpec, add_excel_table, amount_column_indices, apply_amount_number_format
from .layout import SheetOptions, apply_detail_header_style, apply_sheet_options, apply_standard_header_alignment
from .widths import apply_dataframe_widths


def resolve_openpyxl_backend(
    *,
    required_features: tuple[BackendFeature, ...],
    optional_features: tuple[BackendFeature, ...] = (),
    allow_reduced_profile: bool = False,
) -> ResolvedExportBackend:
    return resolve_export_backend(
        required_features=required_features,
        optional_features=optional_features,
        requested_backend=BackendName.OPENPYXL.value,
        allow_reduced_profile=allow_reduced_profile,
        policy=BackendResolutionPolicy.REDUCED_PROFILE_ALLOWED if allow_reduced_profile else BackendResolutionPolicy.AUTO_FALLBACK,
    )


def preserve_literal_cell(cell: Cell) -> Cell:
    if cell.data_type in {"f", "e"}:
        cell.data_type = "s"
    return cell


def write_dataframe_sheet(writer: pd.ExcelWriter, df: pd.DataFrame, *, sheet_name: str, startrow: int = 0,
                          literal_text: bool = False, amount_format: str | None = None) -> object:
    df.to_excel(writer, sheet_name=sheet_name, index=False, startrow=startrow)
    sheet = writer.book[sheet_name]
    if literal_text and len(df.columns):
        for row in sheet.iter_rows(min_row=startrow + 1, max_row=startrow + len(df) + 1, max_col=len(df.columns)):
            for cell in row:
                preserve_literal_cell(cell)
    if amount_format:
        apply_amount_number_format(
            sheet, amount_column_indices(df.columns), amount_format,
            start_row=startrow + 2, end_row=startrow + len(df) + 1,
        )
    return sheet


def finalize_dataframe_sheet(
    ws,
    df: pd.DataFrame,
    *,
    options: SheetOptions | None = None,
    width_overrides: dict[str, float] | None = None,
    style_header: bool = True,
    include_default_width_overrides: bool = True,
) -> None:
    apply_sheet_options(ws, options or SheetOptions())
    if style_header:
        apply_detail_header_style(ws)
    else:
        apply_standard_header_alignment(ws)
    apply_dataframe_widths(ws, df, overrides=width_overrides, include_default_overrides=include_default_width_overrides)


def maybe_add_table(ws, *, name: str) -> None:
    if ws.max_row < 2 or ws.max_column < 1:
        return
    add_excel_table(
        ws,
        TableSpec(
            name=name,
            ref=f"A1:{ws.cell(row=ws.max_row, column=ws.max_column).coordinate}",
        ),
    )
