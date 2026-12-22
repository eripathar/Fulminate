from __future__ import annotations

from collections.abc import Mapping

import pandas as pd
from openpyxl.utils import get_column_letter

DEFAULT_COLUMN_WIDTHS: dict[str, float] = {
    "Matches": 67.0 / 7.0,
    "Variances": 45.0,
    "Status": 20.0,
    "Status Detail": 28.0,
    "Match Step": 18.0,
    "ALGO TIER": 18.0,
    "ALGO SCORE": 12.0,
    "Books GSTIN": 18.0,
    "2B GSTIN": 18.0,
    "GSTR1 GSTIN": 18.0,
    "Books Inv. No.": 18.0,
    "2B Inv. No.": 18.0,
    "GSTR1 Inv. No.": 18.0,
    "Books Inv. Dt.": 14.0,
    "2B Inv. Dt.": 14.0,
    "GSTR1 Inv. Dt.": 14.0,
    "Books Supplier Name": 30.0,
    "2B Supplier Name": 30.0,
    "Books Recipient Name": 30.0,
    "GSTR1 Recipient Name": 30.0,
    "Src": 10.0,
    "2B Src": 10.0,
    "GSTR1 Section": 14.0,
    "source_file": 28.0,
}


def dataframe_column_widths(
    df: pd.DataFrame,
    *,
    min_width: float = 8.0,
    max_width: float = 60.0,
    padding: float = 2.0,
    overrides: Mapping[str, float] | None = None,
    include_default_overrides: bool = True,
) -> dict[str, float]:
    effective_overrides = dict(DEFAULT_COLUMN_WIDTHS) if include_default_overrides else {}
    if overrides:
        effective_overrides.update({str(key): float(value) for key, value in overrides.items()})
    widths: dict[str, float] = {}
    for column_name in df.columns:
        header = str(column_name)
        if header in effective_overrides:
            widths[header] = float(effective_overrides[header])
            continue
        header_length = len(header)
        try:
            data_length = int(df[header].astype(str).str.len().max()) if not df.empty else 0
        except Exception:
            data_length = 0
        widths[header] = max(min_width, min(max_width, max(header_length, data_length) + padding))
    return widths


def apply_dataframe_widths(
    ws,
    df: pd.DataFrame,
    *,
    start_col: int = 1,
    overrides: Mapping[str, float] | None = None,
    min_width: float = 8.0,
    max_width: float = 60.0,
    padding: float = 2.0,
    include_default_overrides: bool = True,
) -> dict[str, float]:
    widths = dataframe_column_widths(
        df,
        min_width=min_width,
        max_width=max_width,
        padding=padding,
        overrides=overrides,
        include_default_overrides=include_default_overrides,
    )
    for column_index, column_name in enumerate(df.columns, start=start_col):
        ws.column_dimensions[get_column_letter(column_index)].width = float(widths[str(column_name)])
    return widths
