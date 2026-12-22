from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .artifacts import (
    _VALIDATION_METRICS,
    _clean_meta_text,
    _error_row,
    _metadata_row,
    _round_metric,
)
from .models import GSTR1ValidationWorkbookSummary


def _metrics_have_any_data(
    pdf_metrics: Dict[str, Optional[float]],
    zip_metrics: Dict[str, Optional[float]],
) -> bool:
    for name in _VALIDATION_METRICS:
        left = pdf_metrics.get(name)
        right = zip_metrics.get(name)
        if left is not None and abs(float(left)) > 0.0:
            return True
        if right is not None and abs(float(right)) > 0.0:
            return True
    return False


def _row_from_metrics(
    period: str,
    table: str,
    particulars: str,
    pdf_metrics: Dict[str, Optional[float]],
    zip_metrics: Dict[str, Optional[float]],
    *,
    tolerance: float,
    remarks: str = "",
) -> Optional[dict]:
    if not _metrics_have_any_data(pdf_metrics, zip_metrics):
        return None

    row = {
        "month": str(period),
        "table": table,
        "particulars": particulars,
        "remarks": remarks,
    }
    comparable = 0
    mismatch = False
    for name in _VALIDATION_METRICS:
        left = pdf_metrics.get(name)
        right = zip_metrics.get(name)
        row[f"pdf_{name}"] = "" if left is None else _round_metric(left)
        row[f"zip_{name}"] = "" if right is None else _round_metric(right)
        if left is None or right is None:
            row[f"diff_{name}"] = ""
            continue
        diff = _round_metric(float(left) - float(right))
        row[f"diff_{name}"] = diff
        comparable += 1
        if abs(diff) > tolerance:
            mismatch = True

    if comparable == 0:
        return None
    row["status"] = "Mismatch" if mismatch else "Match"
    return row


def build_gstr1_validation_rows(
    period: str,
    pdf_metrics: Optional[Dict[Tuple[str, str], Dict[str, Optional[float]]]],
    zip_metrics: Optional[Dict[Tuple[str, str], Dict[str, Optional[float]]]],
    *,
    pdf_metadata: Optional[Dict[str, Optional[str]]] = None,
    zip_metadata: Optional[Dict[str, Optional[str]]] = None,
    tolerance: float = 1.0,
    error: Optional[str] = None,
) -> List[dict]:
    if error:
        lowered = error.lower()
        if "pdf" in lowered and "missing" in lowered:
            return [_error_row(period, "PDF missing", error)]
        if "zip" in lowered and "missing" in lowered:
            return [_error_row(period, "ZIP missing", error)]
        return [_error_row(period, "Validation error", error)]

    pdf_map = pdf_metrics or {}
    zip_map = zip_metrics or {}
    rows: List[dict] = []
    pdf_meta = pdf_metadata or {}
    zip_meta = zip_metadata or {}

    pdf_gstin = _clean_meta_text(pdf_meta.get("gstin"))
    zip_gstin = _clean_meta_text(zip_meta.get("gstin"))
    if pdf_gstin and zip_gstin:
        rows.append(_metadata_row(period, "Metadata GSTIN", pdf_gstin, zip_gstin))

    pdf_period = _clean_meta_text(pdf_meta.get("period"))
    zip_period = _clean_meta_text(zip_meta.get("period"))
    if pdf_period and zip_period:
        rows.append(_metadata_row(period, "Metadata Period", pdf_period, zip_period))

    hsn_warning = _clean_meta_text(zip_meta.get("hsn_schema_warning"))
    if hsn_warning:
        warning_row = _metadata_row(period, "HSN Structure", "Layouts agree", hsn_warning)
        warning_row["status"] = "Mismatch"
        warning_row["remarks"] = hsn_warning
        rows.append(warning_row)

    ordered_keys = list(pdf_map.keys())
    for key in zip_map:
        if key not in pdf_map:
            continue
        if key not in ordered_keys:
            ordered_keys.append(key)

    for table, particulars in ordered_keys:
        row = _row_from_metrics(
            period,
            table,
            particulars,
            pdf_map.get((table, particulars), {}),
            zip_map.get((table, particulars), {}),
            tolerance=tolerance,
        )
        if row is not None:
            rows.append(row)
    return rows


def summarize_gstr1_validation_rows(rows: List[dict]) -> GSTR1ValidationWorkbookSummary:
    summary = GSTR1ValidationWorkbookSummary()
    for row in rows:
        status = str(row.get("status", "")).strip().lower()
        period = str(row.get("month", "")).strip()
        if status in {"error", "review needed"}:
            if status == "review needed" and period and period not in summary.periods_needing_review:
                summary.periods_needing_review.append(period)
            summary.error_rows += 1
            if period and period not in summary.periods_with_errors:
                summary.periods_with_errors.append(period)
            particulars = str(row.get("particulars", "")).strip().lower()
            if particulars == "pdf missing" and period and period not in summary.periods_missing_pdf:
                summary.periods_missing_pdf.append(period)
            elif particulars == "zip missing" and period and period not in summary.periods_missing_zip:
                summary.periods_missing_zip.append(period)
        elif status == "mismatch":
            summary.mismatch_rows += 1
            if period and period not in summary.periods_with_mismatches:
                summary.periods_with_mismatches.append(period)
        elif status == "match":
            summary.matched_rows += 1
    return summary
