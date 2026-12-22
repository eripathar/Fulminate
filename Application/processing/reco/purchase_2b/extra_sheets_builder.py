"""Builders for optional extra analysis sheets in the purchase reco workbook."""

from __future__ import annotations

import pandas as pd

from Application.processing.algo.v2.prologue import PROLOGUE_EXCLUDED_PREFIX, PROLOGUE_NOTE_COLUMN

_NEAR_MISS_SCORE_MIN = 5.0

_WORKSPACE_COLUMNS = [
    "Source", "Doc Type", "GSTIN", "Name", "Period", "Inv No", "Inv Date",
    "IGST", "CGST", "SGST", "Total Tax", "Best Score", "Best Candidate", "Prologue Note",
]


def build_unmatched_df(
    result: object,
    books_map: dict,
    two_b_map: dict,
    *,
    excluded_books_ids: set[str] | None = None,
    excluded_two_b_ids: set[str] | None = None,
) -> pd.DataFrame:
    probable_score = float(
        getattr(getattr(getattr(result, "meta", None), "config_snapshot", None), "probable_score", 9.0) or 9.0
    )
    records = _collect_unmatched_records(
        result, books_map, two_b_map, probable_score,
        excluded_books_ids=excluded_books_ids or set(), excluded_two_b_ids=excluded_two_b_ids or set(),
    )
    records.sort(key=lambda r: (r["GSTIN"] or "￿", r["Period"], r["_source_order"]))
    rows = [{col: rec[col] for col in _WORKSPACE_COLUMNS} for rec in records]
    return pd.DataFrame(rows, columns=_WORKSPACE_COLUMNS)


def _candidate_label(candidate_id: str, books_map: dict, two_b_map: dict) -> str:
    if not candidate_id:
        return ""
    row = books_map.get(candidate_id) or two_b_map.get(candidate_id)
    if not row:
        return ""
    gstin = str(row.get("Supplier GSTIN") or "").strip().upper()
    inv = str(row.get("Invoice number") or "").strip()
    return f"{gstin} | {inv}" if (gstin or inv) else ""


def _collect_unmatched_records(
    result: object, books_map: dict, two_b_map: dict, probable_score: float,
    *, excluded_books_ids: set[str], excluded_two_b_ids: set[str],
) -> list[dict]:
    records: list[dict] = []
    for item in result.unmatched.get("books", []):  # type: ignore[union-attr]
        if getattr(item, "row_id", "") in excluded_books_ids:
            continue
        row = books_map.get(getattr(item, "row_id", ""))
        if not row:
            continue
        score = float(getattr(item, "best_score", 0.0) or 0.0)
        cand_id = str(getattr(item, "best_candidate_id", "") or "")
        records.append({
            "Source": "Books",
            "Doc Type": str(row.get("Document type") or "").strip(),
            "GSTIN": str(row.get("Supplier GSTIN") or "").strip().upper(),
            "Name": str(row.get("Supplier name") or "").strip(),
            "Period": _period_from_row(row),
            "Inv No": str(row.get("Invoice number") or "").strip(),
            "Inv Date": _date_text(row.get("Invoice Date")),
            "IGST": _num(row.get("IGST")),
            "CGST": _num(row.get("CGST")),
            "SGST": _num(row.get("SGST")),
            "Total Tax": round(_num(row.get("IGST")) + _num(row.get("CGST")) + _num(row.get("SGST")) + _num(row.get("Cess")), 2),
            "Best Score": round(score, 2) if score >= _NEAR_MISS_SCORE_MIN else "",
            "Best Candidate": _candidate_label(cand_id, books_map, two_b_map) if score >= _NEAR_MISS_SCORE_MIN else "",
            "Prologue Note": "",
            "_source_order": 0,
        })
    for item in result.unmatched.get("gstr2b", []):  # type: ignore[union-attr]
        if getattr(item, "row_id", "") in excluded_two_b_ids:
            continue
        row = two_b_map.get(getattr(item, "row_id", ""))
        if not row:
            continue
        score = float(getattr(item, "best_score", 0.0) or 0.0)
        cand_id = str(getattr(item, "best_candidate_id", "") or "")
        records.append({
            "Source": "2B",
            "Doc Type": str(row.get("Document type") or "").strip(),
            "GSTIN": str(row.get("Supplier GSTIN") or "").strip().upper(),
            "Name": str(row.get("Supplier name") or "").strip(),
            "Period": _period_from_row(row),
            "Inv No": str(row.get("Invoice number") or "").strip(),
            "Inv Date": _date_text(row.get("Invoice Date")),
            "IGST": _num(row.get("IGST")),
            "CGST": _num(row.get("CGST")),
            "SGST": _num(row.get("SGST")),
            "Total Tax": round(_num(row.get("IGST")) + _num(row.get("CGST")) + _num(row.get("SGST")) + _num(row.get("Cess")), 2),
            "Best Score": round(score, 2) if score >= _NEAR_MISS_SCORE_MIN else "",
            "Best Candidate": _candidate_label(cand_id, books_map, two_b_map) if score >= _NEAR_MISS_SCORE_MIN else "",
            "Prologue Note": "",
            "_source_order": 1,
        })
    for row_dict in two_b_map.values():
        note = str(row_dict.get(PROLOGUE_NOTE_COLUMN, "")).strip()
        if note.startswith(PROLOGUE_EXCLUDED_PREFIX):
            records.append({
                "Source": "2B",
                "Doc Type": str(row_dict.get("Document type") or "").strip(),
                "GSTIN": str(row_dict.get("Supplier GSTIN") or "").strip().upper(),
                "Name": str(row_dict.get("Supplier name") or "").strip(),
                "Period": _period_from_row(row_dict),
                "Inv No": str(row_dict.get("Invoice number") or "").strip(),
                "Inv Date": _date_text(row_dict.get("Invoice Date")),
                "IGST": _num(row_dict.get("IGST")),
                "CGST": _num(row_dict.get("CGST")),
                "SGST": _num(row_dict.get("SGST")),
                "Total Tax": round(_num(row_dict.get("IGST")) + _num(row_dict.get("CGST")) + _num(row_dict.get("SGST")) + _num(row_dict.get("Cess")), 2),
                "Best Score": "",
                "Best Candidate": "",
                "Prologue Note": note,
                "_source_order": 2,
            })
    return records


def _period_from_row(row: dict) -> str:
    date_val = row.get("Invoice Date")
    if date_val is None:
        return ""
    try:
        ts = pd.Timestamp(date_val)
        return f"{ts.month:02d}{ts.year}"
    except Exception:
        return ""


def _date_text(value: object) -> str:
    if value is None:
        return ""
    try:
        ts = pd.Timestamp(value)
        return ts.strftime("%d-%b-%Y")
    except Exception:
        return str(value)


def _num(value: object) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0
