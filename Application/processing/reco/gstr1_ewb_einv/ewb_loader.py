from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Union

from Application.processing.parsers.parser_ewb import parse_ewb
from Application.processing.reco.shared import (
    normalize_gstin,
    normalize_invoice_no_basic,
    normalize_invoice_no_step2,
    parse_any_date,
    round2,
)

from .models import RecoInputError


def _normalise_ewb_row(row: dict) -> dict:
    result = dict(row)
    result["recipient_gstin"] = normalize_gstin(result.get("recipient_gstin", ""))
    result["document_no"] = normalize_invoice_no_basic(result.get("document_no", ""))
    result["_inv_norm"] = normalize_invoice_no_step2(result["document_no"])
    result["document_date"] = parse_any_date(result.get("document_date"))
    result["shipping_bill_date"] = parse_any_date(result.get("shipping_bill_date"))
    for column in ("document_value", "taxable_value", "cess", "igst", "cgst", "sgst", "quantity", "rate"):
        result[column] = round2(result.get(column, 0))
    return result


def load_ewb(
    source: Union[Path, str],
    *,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> List[dict]:
    def report(message: str) -> None:
        if progress_callback:
            progress_callback(message)

    paths = source if isinstance(source, tuple) else (Path(source),)
    path = Path(paths[0])
    report("EWB: loading validated source files...")
    try:
        raw_rows = [row for source_path in paths for row in parse_ewb(Path(source_path))]
    except Exception as exc:
        raise RecoInputError(source_type="E-Way Bill", filename=path.name, reason=str(exc) or type(exc).__name__) from exc
    report(f"EWB: loaded {len(raw_rows)} raw rows")
    rows: List[dict] = []
    for index, raw in enumerate(raw_rows):
        try:
            row = _normalise_ewb_row(raw)
            row["_row_id"] = index + 1
            rows.append(row)
        except Exception as exc:
            raise RecoInputError(source_type="E-Way Bill", filename=path.name, row_number=index + 1, reason=str(exc) or type(exc).__name__) from exc
    report(f"EWB: {len(rows)} rows normalised and ready.")
    return rows
