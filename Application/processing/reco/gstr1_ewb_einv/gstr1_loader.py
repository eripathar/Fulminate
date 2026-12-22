from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Union

from Application.processing.parsers import flatten_gstr1, flatten_gstr1_from_file
from Application.processing.reco.shared import (
    normalize_gstin,
    normalize_invoice_no_basic,
    normalize_invoice_no_step2,
    parse_any_date,
    round2,
)

from .models import RecoInputError
from Application.processing.source_files.gstr1_sets import logical_paths

_G1_EWB_NA_SECTIONS = {
    "B2CS", "B2CSA", "AT", "ATA", "ATADJ", "ATADJA",
    "NIL", "DOC", "DOC_ISSUE",
}


def _normalise_g1_row(row: dict) -> dict:
    result = dict(row)
    result["gstin"] = normalize_gstin(result.get("gstin", ""))
    result["recipient_gstin"] = normalize_gstin(result.get("recipient_gstin", ""))
    result["document_no"] = normalize_invoice_no_basic(result.get("document_no", ""))
    result["_inv_norm"] = normalize_invoice_no_step2(result["document_no"])
    result["document_date"] = parse_any_date(result.get("document_date"))
    result["shipping_bill_date"] = parse_any_date(result.get("shipping_bill_date"))
    for column in (
        "document_value", "taxable_value", "igst", "cgst", "sgst", "cess",
        "nil_amount", "exempt_amount", "nongst_amount", "quantity", "rate",
    ):
        result[column] = round2(result.get(column, 0))
    result["source"] = "G1"
    result["_ewb_applicable"] = str(result.get("section", "")).upper() not in _G1_EWB_NA_SECTIONS
    return result


def load_gstr1(
    source: Union[Path, str, bytes, List[dict]],
    *,
    periods: Optional[List[str]] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> List[dict]:
    def report(message: str) -> None:
        if progress_callback:
            progress_callback(message)

    raw_rows: List[dict] = []
    if isinstance(source, tuple):
        from Application.processing.reco.common.gstr1_files import _as_parser_payload
        for path in logical_paths(source):
            raw_rows.extend(flatten_gstr1(_as_parser_payload(Path(path))))
        source_description = f"{len(source)} validated return files"
    elif isinstance(source, list):
        raw_rows = source
        source_description = f"pre-loaded list ({len(raw_rows)} rows)"
    elif isinstance(source, (bytes, bytearray)):
        report("GSTR-1: parsing ZIP bytes...")
        try:
            raw_rows = flatten_gstr1(bytes(source))
        except Exception as exc:
            raise RecoInputError(source_type="GSTR-1", filename="in-memory ZIP", reason=str(exc) or type(exc).__name__) from exc
        source_description = "bytes (in-memory ZIP)"
    else:
        path = Path(source)
        if not path.exists():
            raise ValueError(f"GSTR-1 source not found: {path}")
        if path.is_dir():
            zip_files = sorted(path.glob("*.zip"))
            if not zip_files:
                raise ValueError(f"No GSTR-1 ZIP files found in folder: {path}")
            report(f"GSTR-1: found {len(zip_files)} ZIP file(s) in {path.name}/")
            for zip_file in logical_paths(zip_files):
                report(f"GSTR-1: reading {zip_file.name}...")
                try:
                    raw_rows.extend(flatten_gstr1_from_file(zip_file))
                except Exception as exc:
                    raise RecoInputError(source_type="GSTR-1", filename=zip_file.name, reason=str(exc) or type(exc).__name__) from exc
            source_description = f"folder: {path} ({len(zip_files)} ZIPs)"
        elif path.suffix.lower() == ".zip":
            report(f"GSTR-1: reading {path.name}...")
            try:
                raw_rows = flatten_gstr1_from_file(path)
            except Exception as exc:
                raise RecoInputError(source_type="GSTR-1", filename=path.name, reason=str(exc) or type(exc).__name__) from exc
            source_description = str(path)
        else:
            raise ValueError(f"Unsupported GSTR-1 source: '{path.suffix}'. Expected .zip file or folder of .zip files.")

    report(f"GSTR-1: loaded {len(raw_rows)} raw rows from {source_description}")
    if periods:
        period_set = {str(period).strip() for period in periods}
        raw_rows = [row for row in raw_rows if str(row.get("period", "")).strip() in period_set]
        report(f"GSTR-1: {len(raw_rows)} rows after period filter {period_set}")

    rows: List[dict] = []
    for index, raw in enumerate(raw_rows):
        try:
            row = _normalise_g1_row(raw)
            row["_row_id"] = index + 1
            rows.append(row)
        except Exception as exc:
            raise RecoInputError(source_type="GSTR-1", filename=source_description, row_number=index + 1, reason=str(exc) or type(exc).__name__) from exc
    report(f"GSTR-1: {len(rows)} rows normalised and ready.")
    return rows
