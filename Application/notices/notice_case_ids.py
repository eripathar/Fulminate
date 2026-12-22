from __future__ import annotations

import re


_SPACE_RE = re.compile(r"\s+")


def case_notice_ids(case_data: dict[str, object]) -> list[str]:
    """Return the distinct notice identifiers represented by a captured case."""
    output: list[str] = []

    def add(value: object) -> None:
        normalized = _normalize_text(value)
        if normalized and normalized.casefold() not in {item.casefold() for item in output}:
            output.append(normalized)

    for entry in case_data.get("source_entries") or ():
        add((entry or {}).get("notice_id"))
    for tab in (case_data.get("tabs") or {}).values():
        records = [*(tab.get("records") or ())]
        for table in tab.get("tables") or ():
            records.extend(table.get("records") or ())
        for record in records:
            for key in ("notice_no", "notice_number", "notice_id", "notice_order_id", "notice_demand_order_id"):
                add((record or {}).get(key))
    if str(case_data.get("docket_type") or "") == "file_only":
        add(case_data.get("case_id"))
    return output


def _normalize_text(value: object) -> str:
    return _SPACE_RE.sub(" ", str(value or "")).strip()
