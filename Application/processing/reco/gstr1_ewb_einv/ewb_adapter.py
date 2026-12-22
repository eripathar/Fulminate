"""EWB source adapters over the existing portal parsers and robust preparation."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pandas as pd

from Application.processing.parsers.parser_ewaybill_portal import parse_ewaybill_portal

from .models import RecoInputError

from .ewb_core import (
    EWB_SOURCE_EWAY_PORTAL,
    EWB_SOURCE_GST_PORTAL,
    _map_gst_portal_ewb_row,
    _prepare_ewb_dataframe,
)


def load_ewb_source_rows(
    sources: Iterable[Path | str],
    *,
    source_kind: str,
) -> list[dict[str, object]]:
    paths = [Path(source) for source in sources]
    if source_kind == EWB_SOURCE_EWAY_PORTAL:
        rows: list[dict[str, object]] = []
        for path in paths:
            try:
                rows.extend(parse_ewaybill_portal(path))
            except Exception as exc:
                raise RecoInputError(source_type="E-Way Bill", filename=path.name, reason=str(exc) or type(exc).__name__) from exc
        return rows
    if source_kind == EWB_SOURCE_GST_PORTAL:
        from Application.processing.parsers.parser_ewb import parse_ewb

        rows: list[dict[str, object]] = []
        for path in paths:
            try:
                parsed_rows = parse_ewb(path)
            except Exception as exc:
                raise RecoInputError(source_type="E-Way Bill", filename=path.name, reason=str(exc) or type(exc).__name__) from exc
            for row_number, row in enumerate(parsed_rows, start=1):
                try:
                    rows.append(_map_gst_portal_ewb_row(row))
                except Exception as exc:
                    raise RecoInputError(source_type="E-Way Bill", filename=path.name, row_number=row_number, reason=str(exc) or type(exc).__name__) from exc
        return rows
    raise ValueError(f"Unknown EWB source kind: {source_kind}")


def prepare_ewb_source(
    rows: list[dict[str, object]],
    *,
    selected_gstin: str,
    fy: str,
) -> pd.DataFrame:
    return _prepare_ewb_dataframe(rows, selected_gstin=selected_gstin, fy=fy)


__all__ = ["load_ewb_source_rows", "prepare_ewb_source"]
