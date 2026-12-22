from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any


def direct_notice_case_payload(
    *,
    case_id: str,
    gstin: str,
    source_row: dict[str, Any],
    case_dir: str,
    storage_fy: str,
    downloads: list[dict[str, Any]],
    warnings: list[str],
) -> dict[str, Any]:
    """Represent a dashboard document row without inventing case-page tabs."""
    saved_downloads = [item for item in downloads if item.get("saved") and item.get("path")]
    capture_warnings = list(dict.fromkeys(warnings))
    if not saved_downloads and "direct_download_not_captured" not in capture_warnings:
        capture_warnings.append("direct_download_not_captured")

    record: dict[str, Any] = {
        "notice_id": case_id,
        "type": source_row.get("type", "Notice"),
        "description": source_row.get("description", ""),
        "issued_date": source_row.get("issued_date", ""),
        "due_date": source_row.get("due_date", ""),
        "attachment_count": len(saved_downloads),
        "downloaded_attachments": saved_downloads,
    }
    if not saved_downloads:
        record["download_status"] = "Document download could not be captured."

    capture_status = "captured_with_warnings" if capture_warnings else "captured"
    return {
        "case_id": case_id,
        "gstin": gstin,
        "created_on": source_row.get("issued_date", ""),
        "tax_periods": "",
        "case_status": source_row.get("description", "") or "Notice",
        "case_dir": case_dir,
        "financial_year": storage_fy,
        "storage_fy": storage_fy,
        "notice_type": source_row.get("type", "Notice"),
        "docket_type": "file_only",
        "metadata": {},
        "tabs": {
            "NOTICE": {
                "columns": ["Notice Id", "Type", "Description", "Issued Date", "Due Date", "Attachment Count"],
                "records": [record],
                "tables": [],
                "capture_status": capture_status,
                "capture_warnings": capture_warnings,
            }
        },
        "file_attachments": [],
        "capture_status": capture_status,
        "capture_warnings": capture_warnings,
        "source_entries": [dict(source_row)],
    }


def portable_case_dir(case_dir: Path, download_dir: Path) -> str:
    try:
        return case_dir.resolve().relative_to(download_dir.resolve().parent).as_posix()
    except Exception:
        return case_dir.as_posix()


def _portable_file_path(path_value: str, notices_root: Path) -> str:
    raw = re.sub(r"\s+", " ", str(path_value or "")).strip()
    if not raw:
        return ""
    candidate = Path(raw)
    if not candidate.is_absolute():
        return candidate.as_posix()
    try:
        return candidate.resolve().relative_to(notices_root.resolve()).as_posix()
    except Exception:
        return candidate.as_posix()


def portable_case_payload(case_data: dict[str, Any], notices_root: Path) -> dict[str, Any]:
    out = copy.deepcopy(case_data)
    out["case_dir"] = _portable_file_path(str(out.get("case_dir", "")), notices_root)
    if out.get("inline_capture"):
        out["inline_capture"] = _portable_file_path(str(out["inline_capture"]), notices_root)

    def rewrite_attachment_paths(value: Any) -> None:
        if isinstance(value, dict):
            if "path" in value and any(key in value for key in ("saved", "sha256", "error")):
                value["path"] = _portable_file_path(str(value.get("path", "")), notices_root)
            for child in value.values():
                rewrite_attachment_paths(child)
        elif isinstance(value, list):
            for child in value:
                rewrite_attachment_paths(child)

    rewrite_attachment_paths(out)
    return out


def rewrite_committed_paths(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: rewrite_committed_paths(item, mapping) for key, item in value.items()}
    if isinstance(value, list):
        return [rewrite_committed_paths(item, mapping) for item in value]
    if isinstance(value, str):
        return mapping.get(value, value)
    return value
