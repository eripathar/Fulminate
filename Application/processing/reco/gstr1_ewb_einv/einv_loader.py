from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Union

from Application.processing.parsers.parser_einvoice import parse_einv
from Application.processing.reco.shared import (
    normalize_gstin,
    normalize_invoice_no_basic,
    normalize_invoice_no_step2,
    parse_any_date,
    round2,
    to_text,
)

from .models import RecoInputError

_EINV_AUTOPOP_SUCCESS = {"auto-populated", "autopopulated", "auto populated"}


def _normalise_einv_row(row: dict) -> dict:
    result = dict(row)
    result["recipient_gstin"] = normalize_gstin(result.get("recipient_gstin", ""))
    result["document_no"] = normalize_invoice_no_basic(result.get("document_no", ""))
    result["_inv_norm"] = normalize_invoice_no_step2(result["document_no"])
    result["irn"] = to_text(result.get("irn", "")).strip()
    for column in ("document_date", "irn_date", "autopop_date"):
        result[column] = parse_any_date(result.get(column))
    for column in ("document_value", "taxable_value", "igst", "cgst", "sgst", "cess", "quantity", "rate"):
        result[column] = round2(result.get(column, 0))
    status = to_text(result.get("einv_status", "")).strip()
    result["_irn_valid"] = status == "1" or status.lower() == "valid"
    result["_autopop_ok"] = to_text(result.get("autopop_status", "")).strip().lower() in _EINV_AUTOPOP_SUCCESS
    return result


def load_einv(
    source: Union[Path, str],
    *,
    include_cancelled: bool = True,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> List[dict]:
    def report(message: str) -> None:
        if progress_callback:
            progress_callback(message)

    paths = source if isinstance(source, tuple) else (Path(source),)
    path = Path(paths[0])
    report("E-Invoice: loading validated source files...")
    try:
        raw_rows = [row for source_path in paths for row in parse_einv(Path(source_path), allow_ambiguous=True)]
    except Exception as exc:
        raise RecoInputError(source_type="E-Invoice", filename=path.name, reason=str(exc) or type(exc).__name__) from exc
    report(f"E-Invoice: loaded {len(raw_rows)} raw rows")
    rows: List[dict] = []
    skipped_cancelled = 0
    for index, raw in enumerate(raw_rows):
        try:
            row = _normalise_einv_row(raw)
            row["_row_id"] = index + 1
            if not row["_irn_valid"] and not include_cancelled:
                skipped_cancelled += 1
                continue
            rows.append(row)
        except Exception as exc:
            raise RecoInputError(source_type="E-Invoice", filename=path.name, row_number=index + 1, reason=str(exc) or type(exc).__name__) from exc
    if skipped_cancelled:
        report(f"E-Invoice: skipped {skipped_cancelled} cancelled IRNs")
    report(f"E-Invoice: {len(rows)} rows normalised and ready.")
    return rows
