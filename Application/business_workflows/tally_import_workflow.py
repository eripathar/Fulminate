"""One Tally import operation used by desktop and private transports."""
from __future__ import annotations

import math
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable

from Application.business_workflows.processing_launch_workflow import load_tally_import_result
from Application.processing.clients.folders import extract_gstin_from_folder


def import_tally_workbooks(*, b2b_path: Path, b2b_sheet: str, cdn_path: Path | None,
                           cdn_sheet: str | None, gstin_folder: str,
                           ignore_reverse_charge: bool,
                           create_import: Callable[[Iterable[dict]], tuple[str, int]]) -> dict:
    from Application.processing.reco.purchase_2b.tally_vouchers import inspect_tally_sheet

    b2b_path = Path(str(b2b_path or "")).resolve()
    cdn_path = Path(str(cdn_path or "")).resolve() if cdn_path else None
    expected_gstin = extract_gstin_from_folder(str(gstin_folder or "").strip())
    mismatch_lines: list[str] = []
    b2b_context = inspect_tally_sheet(b2b_path, b2b_sheet)
    if expected_gstin and b2b_context.registration_gstin and b2b_context.registration_gstin != expected_gstin:
        mismatch_lines.append(
            f"Tally B2B file: {b2b_context.registration_gstin}, selected client: {expected_gstin}"
        )
    if cdn_path is not None and cdn_sheet:
        cdn_context = inspect_tally_sheet(cdn_path, cdn_sheet)
        if expected_gstin and cdn_context.registration_gstin and cdn_context.registration_gstin != expected_gstin:
            mismatch_lines.append(
                f"Tally CDN file: {cdn_context.registration_gstin}, selected client: {expected_gstin}"
            )
    warning_text = ""
    if mismatch_lines:
        warning_text = "\n".join(["GSTIN Mismatch! Proceed with caution", *mismatch_lines])
    combined_df, periods, summary = load_tally_import_result(
        b2b_path=b2b_path,
        b2b_sheet=b2b_sheet,
        cdn_path=cdn_path,
        cdn_sheet=cdn_sheet,
        ignore_reverse_charge=bool(ignore_reverse_charge),
    )
    purchase_rows = (_serialize_row(record) for record in combined_df.to_dict("records"))
    import_ref, row_count = create_import(purchase_rows)
    return dict(
        import_ref=import_ref,
        periods=[str(item) for item in periods],
        summary=str(summary or ""),
        row_count=row_count,
        warning=warning_text,
    )


def _serialize_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {str(key): _json_safe_value(value) for key, value in row.items()}


def _json_safe_value(value: Any) -> Any:
    if hasattr(value, "item") and callable(getattr(value, "item")):
        try:
            return _json_safe_value(value.item())
        except Exception:
            pass
    if value is None:
        return None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float) and math.isnan(value):
        return None
    if hasattr(value, "isoformat") and callable(getattr(value, "isoformat")):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    return value
