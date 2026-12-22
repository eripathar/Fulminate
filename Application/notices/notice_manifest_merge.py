from __future__ import annotations

from copy import deepcopy


def _key(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def _view_status(value: object) -> str:
    return "seen" if value == "known" else str(value or "new")


def merge_discovery_into_manifest(manifest: dict, discovery: dict) -> dict:
    """Join app-data discovery status with committed portable case snapshots."""
    result = deepcopy(manifest)
    cases = list(result.get("cases") or ())
    by_portal_id: dict[str, dict] = {}
    for case in cases:
        for value in (case.get("case_id", ""), *(entry.get("notice_id", "") for entry in case.get("source_entries") or ())):
            if _key(value):
                by_portal_id[_key(value)] = case

    for entry in discovery.get("entries") or ():
        row = dict(entry.get("latest_row") or {})
        matched = by_portal_id.get(_key(entry.get("portal_notice_id") or row.get("notice_id")))
        if matched is not None:
            matched["source_entry_id"] = entry.get("entry_id", "")
            matched["view_status"] = _view_status(entry.get("status"))
            matched["details_status"] = "downloaded"
            continue
        cases.append({
            "case_id": row.get("notice_id") or entry.get("entry_id", ""),
            "source_entry_id": entry.get("entry_id", ""),
            "view_status": _view_status(entry.get("status")),
            "details_status": "summary_only",
            "capture_status": "summary_only",
            "notice_type": row.get("type") or row.get("description") or "Notice",
            "created_on": row.get("issued_date", ""),
            "due_date": row.get("due_date", ""),
            "tax_periods": "",
            "metadata": {"description": row.get("description", "")},
            "source_entries": [row],
            "tabs": {},
            "file_attachments": [],
        })
    result["cases"] = cases
    result["notice_history_count"] = len(cases)
    result["discovery_revision"] = int(discovery.get("revision", 0))
    result["last_checked_at"] = discovery.get("last_checked_at", "")
    result["last_scan_status"] = discovery.get("last_scan_status", "")
    return result
