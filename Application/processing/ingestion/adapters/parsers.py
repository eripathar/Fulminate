"""Parser adapters that emit canonical, parser-locked DataFrames."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd

from Application.processing.ingestion.gstr2b_files import combine_gstr2b_json_set
from Application.processing.parsers import (
    flatten_gstr1_from_file,
    flatten_gstr2b,
    flatten_gstr2b_from_file,
    flatten_gstr3b_from_file,
)

from ...core.enums import SourceType
from ...core.exceptions import ParseError
from ...core.models import FileRecord
from ..split_files import identify_split_file_set, select_primary_records

_GSTR1_PARSER_VERSION = "returns_parsers.gstr1zip.v1"
_GSTR2B_PARSER_VERSION = "returns_parsers.gstr2bjson.v1"
_GSTR3B_PARSER_VERSION = "returns_parsers.gstr3bjson.v1"


def _string(value: Any) -> str:
    return "" if value is None else str(value)


def _attach_attrs(
    frame: pd.DataFrame,
    *,
    file_id: str,
    parser_version: str,
    source_type: SourceType,
) -> pd.DataFrame:
    frame.attrs["source_locked"] = True
    frame.attrs["file_id"] = file_id
    frame.attrs["parser_version"] = parser_version
    frame.attrs["source_type"] = source_type.value
    return frame


def _build_frame(rows: Iterable[dict[str, Any]], *, file_id: str, parser_version: str, source_type: SourceType) -> pd.DataFrame:
    frame = pd.DataFrame(list(rows))
    return _attach_attrs(frame, file_id=file_id, parser_version=parser_version, source_type=source_type)


def _canonical_gstr1_row(row: dict[str, Any], record: FileRecord) -> dict[str, Any]:
    return {
        "period": _string(row.get("period")),
        "section": _string(row.get("section")),
        "gstin": _string(row.get("recipient_gstin") or row.get("gstin")),
        "owner_gstin": _string(row.get("gstin")),
        "recipient_gstin": _string(row.get("recipient_gstin")),
        "trade_name": _string(row.get("trade_name")),
        "document_type": _string(row.get("document_type")),
        "document_no": _string(row.get("document_no")),
        "document_date": _string(row.get("document_date")),
        "document_value": row.get("document_value"),
        "place_of_supply": _string(row.get("place_of_supply")),
        "reverse_charge": _string(row.get("reverse_charge")),
        "taxable_value": row.get("taxable_value"),
        "rate": row.get("rate"),
        "igst": row.get("igst"),
        "cgst": row.get("cgst"),
        "sgst": row.get("sgst"),
        "cess": row.get("cess"),
        "record_source": record.record_source,
        "file_id": record.file_id,
        "invoice_type": _string(row.get("invoice_type")),
        "ecommerce_gstin": _string(row.get("ecommerce_gstin")),
    }


def _canonical_gstr2b_row(row: dict[str, Any], file_id: str, record_source: str) -> dict[str, Any]:
    return {
        "period": _string(row.get("period")),
        "section": _string(row.get("section")),
        "gstin": _string(row.get("supplier_gstin") or row.get("gstin")),
        "owner_gstin": _string(row.get("gstin")),
        "supplier_gstin": _string(row.get("supplier_gstin")),
        "trade_name": _string(row.get("trade_name")),
        "document_type": _string(row.get("document_type")),
        "document_no": _string(row.get("document_no")),
        "document_date": _string(row.get("document_date")),
        "document_value": row.get("document_value"),
        "place_of_supply": _string(row.get("place_of_supply")),
        "reverse_charge": _string(row.get("reverse_charge")),
        "taxable_value": row.get("taxable_value"),
        "rate": row.get("rate"),
        "igst": row.get("igst"),
        "cgst": row.get("cgst"),
        "sgst": row.get("sgst"),
        "cess": row.get("cess"),
        "record_source": record_source,
        "file_id": file_id,
        "itc_available": _string(row.get("itc_available")),
        "source_type": _string(row.get("source_type")),
        "note_type": _string(row.get("note_type")),
    }


def _canonical_gstr3b_row(row: dict[str, Any], record: FileRecord, period: str) -> dict[str, Any]:
    canonical = {
        "period": period,
        "section": "SUMMARY",
        "gstin": _string(record.gstin),
        "owner_gstin": _string(record.gstin),
        "document_type": "SUMMARY",
        "record_source": record.record_source,
        "file_id": record.file_id,
    }
    canonical.update(row)
    canonical["Period"] = period
    return canonical


def parse_gstr1_period_records(records: Sequence[FileRecord]) -> pd.DataFrame:
    if not records:
        raise ParseError("parse_gstr1_period_records requires at least one FileRecord")
    record = select_primary_records(records)[-1]
    rows = [_canonical_gstr1_row(row, record) for row in flatten_gstr1_from_file(record.path)]
    return _build_frame(rows, file_id=record.file_id, parser_version=_GSTR1_PARSER_VERSION, source_type=SourceType.GSTR1)


def parse_gstr2b_period_records(records: Sequence[FileRecord]) -> pd.DataFrame:
    if not records:
        raise ParseError("parse_gstr2b_period_records requires at least one FileRecord")
    split_set = identify_split_file_set(records)
    selected = select_primary_records(records)
    if len(selected) == 1 and not selected[0].is_split_part:
        record = selected[0]
        rows = [
            _canonical_gstr2b_row(row, file_id=record.file_id, record_source=record.record_source)
            for row in flatten_gstr2b_from_file(record.path)
        ]
        if rows or not split_set.summary_records or not split_set.detail_records:
            return _build_frame(rows, file_id=record.file_id, parser_version=_GSTR2B_PARSER_VERSION, source_type=SourceType.GSTR2B)
        selected = [split_set.summary_records[-1], *split_set.detail_records]

    summary_record = next((record for record in selected if record.metadata.get("split_kind") == "summary"), selected[0])
    merged = combine_gstr2b_json_set(
        [record.path for record in selected],
        expected_period=_string(summary_record.period),
    )
    rows = [
        _canonical_gstr2b_row(row, file_id=summary_record.file_id, record_source=summary_record.record_source)
        for row in flatten_gstr2b(merged)
    ]
    return _build_frame(rows, file_id=summary_record.file_id, parser_version=_GSTR2B_PARSER_VERSION, source_type=SourceType.GSTR2B)


def parse_gstr3b_period_records(records: Sequence[FileRecord]) -> pd.DataFrame:
    if not records:
        raise ParseError("parse_gstr3b_period_records requires at least one FileRecord")
    record = select_primary_records(records)[-1]
    rows_by_sheet = flatten_gstr3b_from_file(record.path)
    period = _string(record.period)
    summary_rows = rows_by_sheet.get("summary", [])
    rows = [_canonical_gstr3b_row(row, record, period) for row in summary_rows]
    return _build_frame(rows, file_id=record.file_id, parser_version=_GSTR3B_PARSER_VERSION, source_type=SourceType.GSTR3B)
