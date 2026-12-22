from __future__ import annotations

import pandas as pd

from Application.processing.algo.v2.records import Signal, TraceBuckets
from Application.processing.reco.common.two_way_reco_settings_profile import normalize_party_name_source as _normalize_party_name_mode

TRACE_COLUMN_EXACT = "exact matches"
TRACE_COLUMN_WITHIN_TOL = "within tolerance"
TRACE_COLUMN_BEYOND_TOL = "beyond tolerance"
TAX_BASIS_AUDIT_COLUMNS = ["Tax Basis Type", "Supplied Total Tax", "Tax Head Sum", "Tax Variance", "Selected Tax Basis"]

STATUS_EXACT = "Exact"
STATUS_STRONG = "Strong"
STATUS_PROBABLE = "Probable"
STATUS_BOOKS_ONLY = "In Books, Not in GSTR1"
STATUS_GSTR1_ONLY = "In GSTR1, Not in Books"
STATUS_ORDER = (STATUS_EXACT, STATUS_STRONG, STATUS_PROBABLE, STATUS_BOOKS_ONLY, STATUS_GSTR1_ONLY)
MATCH_STEP_ORDER = (
    "1_exact",
    "1_exact_second_pass",
    "2_norm_inv",
    "2_norm_inv_probable",
    "2_norm_inv_second_pass",
    "2_norm_inv_second_pass_third_pass_reranked",
    "3_no_gstin",
    "3_no_gstin_probable",
    "3_no_gstin_second_pass",
    "3_no_gstin_second_pass_third_pass_reranked",
    "4_date_tol",
    "4_date_tol_second_pass",
    "4_date_tol_second_pass_third_pass_reranked",
    "6_fallback",
    "6_fallback_no_invoice_probable",
    "6_fallback_suggested",
    "9_fuzzy",
)
DISPLAY_TIER_MAP = {
    STATUS_EXACT: "Exact",
    STATUS_STRONG: "Strong",
    STATUS_PROBABLE: "Probable",
    "Mismatch": "Mismatch",
    STATUS_BOOKS_ONLY: "in books, not in GSTR1",
    STATUS_GSTR1_ONLY: "in GSTR1, not in books",
}
DISPLAY_TIER_ORDER = ("Exact", "Strong", "Probable", "Mismatch", "in books, not in GSTR1", "in GSTR1, not in books")

_BASE_FULL_RECO_COLUMNS = [
    "Books GSTIN",
    "Books Inv. No.",
    "Books Inv. Dt.",
    "Books Inv. Val.",
    "Books Taxbl. Val.",
    "Books IGST",
    "Books CGST",
    "Books SGST",
    "Books Cess",
    "GSTR1 Section",
    "GSTR1 GSTIN",
    "GSTR1 Inv. No.",
    "GSTR1 Inv. Dt.",
    "GSTR1 Inv. Val.",
    "GSTR1 Taxbl. Val.",
    "GSTR1 IGST",
    "GSTR1 CGST",
    "GSTR1 SGST",
    "GSTR1 Cess",
    "Diff. Taxbl. Val.",
    "Diff. IGST",
    "Diff. CGST",
    "Diff. SGST",
    "Diff. Cess",
    "Books_S.No.",
    "Status",
    "Status Detail",
    "Match Step",
    "ALGO TIER",
    "Tier Cap Reason",
    "ALGO SCORE",
    TRACE_COLUMN_EXACT,
    TRACE_COLUMN_WITHIN_TOL,
    TRACE_COLUMN_BEYOND_TOL,
]
FULL_RECO_COLUMNS = [
    "Books GSTIN",
    "Books Recipient Name",
    "Books Inv. No.",
    "Books Inv. Dt.",
    "Books Inv. Val.",
    "Books Taxbl. Val.",
    "Books IGST",
    "Books CGST",
    "Books SGST",
    "Books Cess",
    "GSTR1 Section",
    "GSTR1 GSTIN",
    "GSTR1 Recipient Name",
    "GSTR1 Inv. No.",
    "GSTR1 Inv. Dt.",
    "GSTR1 Inv. Val.",
    "GSTR1 Taxbl. Val.",
    "GSTR1 IGST",
    "GSTR1 CGST",
    "GSTR1 SGST",
    "GSTR1 Cess",
    "Diff. Taxbl. Val.",
    "Diff. IGST",
    "Diff. CGST",
    "Diff. SGST",
    "Diff. Cess",
    "Books_S.No.",
    "Status",
    "Status Detail",
    "Match Step",
    "ALGO TIER",
    "Tier Cap Reason",
    "ALGO SCORE",
    TRACE_COLUMN_EXACT,
    TRACE_COLUMN_WITHIN_TOL,
    TRACE_COLUMN_BEYOND_TOL,
]


def get_full_reco_columns(party_name_source: str) -> list[str]:
    mode = _normalize_party_name_mode(party_name_source)
    if mode == "both":
        return list(FULL_RECO_COLUMNS)
    return ["Books GSTIN", "Party Name", *_BASE_FULL_RECO_COLUMNS[1:]]


def build_matched_row(
    books_row: dict[str, object],
    gstr1_row: dict[str, object],
    status: str,
    score: float,
    match_step: str,
    tier_cap_reasons: list[str],
    signals: list[Signal],
    trace_buckets: TraceBuckets,
    party_name_source: str,
) -> dict[str, object]:
    return make_full_row(
        books_row=books_row,
        gstr1_row=gstr1_row,
        status=status,
        status_detail=render_status_detail(signals),
        match_step=match_step,
        algo_tier=resolve_display_tier(status),
        tier_cap_reason=" | ".join(tier_cap_reasons),
        algo_score=round(float(score or 0.0), 4),
        trace_buckets=trace_buckets,
        party_name_mode=_normalize_party_name_mode(party_name_source),
        books_name=text_of(books_row.get("Recipient name")).strip(),
        portal_name=text_of(gstr1_row.get("Recipient name")).strip(),
    )


def build_unmatched_row(
    books_row: dict[str, object] | None,
    gstr1_row: dict[str, object] | None,
    status: str,
    best_score: float,
    party_name_source: str,
) -> dict[str, object]:
    return make_full_row(
        books_row=books_row or {},
        gstr1_row=gstr1_row or {},
        status=status,
        status_detail="No accepted GSTR1 candidate" if status == STATUS_BOOKS_ONLY else "No accepted books candidate",
        match_step="",
        algo_tier=resolve_display_tier(status),
        tier_cap_reason="",
        algo_score=round(float(best_score or 0.0), 4),
        trace_buckets=TraceBuckets(),
        party_name_mode=_normalize_party_name_mode(party_name_source),
        books_name=text_of((books_row or {}).get("Recipient name")).strip(),
        portal_name=text_of((gstr1_row or {}).get("Recipient name")).strip(),
    )


def make_full_row(
    *,
    books_row: dict[str, object],
    gstr1_row: dict[str, object],
    status: str,
    status_detail: str,
    match_step: str,
    algo_tier: str,
    tier_cap_reason: str,
    algo_score: float,
    trace_buckets: TraceBuckets,
    party_name_mode: str,
    books_name: str,
    portal_name: str,
) -> dict[str, object]:
    exact_text, within_tol_text, beyond_tol_text = render_trace_columns(trace_buckets)
    return {
        "Books GSTIN": text_of(books_row.get("Recipient GSTIN")).strip().upper(),
        **_party_name_cells(books_name, portal_name, party_name_mode, "Books Recipient Name", "GSTR1 Recipient Name"),
        "Books Inv. No.": text_of(books_row.get("Invoice number")).strip(),
        "Books Inv. Dt.": format_date(books_row.get("Invoice Date")),
        "Books Inv. Val.": value_or_blank(books_row.get("Invoice Value")),
        "Books Taxbl. Val.": value_or_blank(books_row.get("Taxable value")),
        "Books IGST": value_or_blank(books_row.get("IGST")),
        "Books CGST": value_or_blank(books_row.get("CGST")),
        "Books SGST": value_or_blank(books_row.get("SGST")),
        "Books Cess": value_or_blank(books_row.get("Cess")),
        "Books Total Tax": _effective_total_tax(books_row),
        "GSTR1 Section": text_of(gstr1_row.get("section")).strip(),
        "GSTR1 GSTIN": text_of(gstr1_row.get("Recipient GSTIN")).strip().upper(),
        "GSTR1 Inv. No.": text_of(gstr1_row.get("Invoice number")).strip(),
        "GSTR1 Inv. Dt.": format_date(gstr1_row.get("Invoice Date")),
        "GSTR1 Inv. Val.": value_or_blank(gstr1_row.get("Invoice Value")),
        "GSTR1 Taxbl. Val.": value_or_blank(gstr1_row.get("Taxable value")),
        "GSTR1 IGST": value_or_blank(gstr1_row.get("IGST")),
        "GSTR1 CGST": value_or_blank(gstr1_row.get("CGST")),
        "GSTR1 SGST": value_or_blank(gstr1_row.get("SGST")),
        "GSTR1 Cess": value_or_blank(gstr1_row.get("Cess")),
        "GSTR1 Total Tax": _tax_total(gstr1_row),
        "Diff. Taxbl. Val.": diff_value(books_row, gstr1_row, "Taxable value"),
        "Diff. IGST": diff_value(books_row, gstr1_row, "IGST"),
        "Diff. CGST": diff_value(books_row, gstr1_row, "CGST"),
        "Diff. SGST": diff_value(books_row, gstr1_row, "SGST"),
        "Diff. Cess": diff_value(books_row, gstr1_row, "Cess"),
        "Books_S.No.": text_of(books_row.get("Books S.No.")).strip(),
        "Status": status,
        "Status Detail": status_detail,
        "Match Step": match_step,
        "ALGO TIER": algo_tier,
        "Tier Cap Reason": tier_cap_reason,
        "ALGO SCORE": algo_score,
        TRACE_COLUMN_EXACT: exact_text,
        TRACE_COLUMN_WITHIN_TOL: within_tol_text,
        TRACE_COLUMN_BEYOND_TOL: beyond_tol_text,
        **_tax_basis_audit(books_row),
    }


def build_summary(df_full: pd.DataFrame, group_column: str, order: tuple[str, ...]) -> pd.DataFrame:
    rows = []
    for value in order:
        filtered = df_full[df_full[group_column] == value] if not df_full.empty else pd.DataFrame(columns=df_full.columns)
        rows.append(
            {
                group_column: value,
                "Count": int(len(filtered.index)),
                "Books Taxbl. Val.": sum_column(filtered, "Books Taxbl. Val."),
                "GSTR1 Taxbl. Val.": sum_column(filtered, "GSTR1 Taxbl. Val."),
            }
        )
    return pd.DataFrame(rows)


def match_step_sort_key(value: object) -> int:
    text = text_of(value).strip()
    return MATCH_STEP_ORDER.index(text) if text in MATCH_STEP_ORDER else len(MATCH_STEP_ORDER)


def choose_party_names(books_row: dict[str, object], gstr1_row: dict[str, object], source: str) -> tuple[str, str]:
    books_name = text_of(books_row.get("Recipient name")).strip()
    portal_name = text_of(gstr1_row.get("Recipient name")).strip()
    mode = _normalize_party_name_mode(source)
    if mode == "both":
        return books_name, portal_name
    chosen = portal_name or books_name if mode == "portal" else books_name or portal_name
    return chosen, chosen


def _party_name_cells(books_name: str, portal_name: str, mode: str, books_label: str, portal_label: str) -> dict[str, object]:
    if mode == "both":
        return {
            books_label: books_name,
            portal_label: portal_name,
        }
    return {
        "Party Name": portal_name or books_name if mode == "portal" else books_name or portal_name,
    }


def render_status_detail(signals: list[Signal]) -> str:
    parts = [signal_phrase(first_signal(signals, prefix)) for prefix in ("INV_", "TAX_", "NAME_", "DATE_")]
    return " | ".join(part for part in parts if part) or "Algorithm-reviewed match"


def signal_phrase(signal: Signal | None) -> str:
    if signal is None:
        return ""
    if signal.name.startswith("INV_"):
        return "Inv# match"
    if signal.name.startswith("TAX_") or signal.name.startswith("VAL_"):
        return "Amounts reviewed"
    if signal.name.startswith("NAME_"):
        return "Name similarity used"
    if signal.name.startswith("DATE_"):
        return "Date rule used"
    return ""


def first_signal(signals: list[Signal], prefix: str) -> Signal | None:
    for signal in signals:
        if signal.name.startswith(prefix):
            return signal
    return None


def render_trace_columns(trace_buckets: TraceBuckets) -> tuple[str, str, str]:
    return (_render_bucket(trace_buckets.exact), _render_bucket(trace_buckets.within_tolerance), _render_bucket(trace_buckets.beyond_tolerance))


def resolve_display_tier(value: str) -> str:
    return DISPLAY_TIER_MAP.get(str(value or "").strip(), str(value or "").strip())


def _render_bucket(tokens) -> str:
    parts = [str(token.display_text).strip() for token in tokens if str(token.display_text).strip()]
    return " | ".join(parts)


def diff_value(books_row: dict[str, object], gstr1_row: dict[str, object], key: str) -> float | None:
    left = number_of(books_row.get(key))
    right = number_of(gstr1_row.get(key))
    if left == 0.0 and right == 0.0:
        return None
    return round(left - right, 2)


def sum_column(df: pd.DataFrame, column: str) -> float:
    if df.empty or column not in df.columns:
        return 0.0
    return float(pd.to_numeric(df[column], errors="coerce").fillna(0.0).sum())


def value_or_blank(value: object) -> float | None:
    numeric = number_of(value)
    return None if numeric == 0.0 else numeric


def _tax_total(row: dict[str, object]) -> float | None:
    if not row:
        return None
    return round(sum(number_of(row.get(column)) for column in ("IGST", "CGST", "SGST", "Cess")), 2)


def _effective_total_tax(row: dict[str, object]) -> float | None:
    if not row:
        return None
    value = row.get("_authoritative_total_tax")
    return number_of(value) if value is not None and str(value).strip() not in {"", "<NA>"} else _tax_total(row)


def _tax_basis_audit(row: dict[str, object]) -> dict[str, object]:
    basis_type = text_of(row.get("_tax_basis_type"))
    return {
        "Tax Basis Type": basis_type,
        "Supplied Total Tax": value_or_blank(row.get("Total Tax")),
        "Tax Head Sum": value_or_blank(row.get("_tax_head_sum")),
        "Tax Variance": value_or_blank(row.get("_tax_basis_variance")),
        "Selected Tax Basis": "Total Tax" if basis_type in {"total_tax_only", "conflict_total_tax"} else ("Tax heads" if basis_type else ""),
    }


def number_of(value: object) -> float:
    try:
        return round(float(value or 0.0), 2)
    except Exception:
        return 0.0


def format_date(value: object) -> str:
    return value.strftime("%d-%m-%Y") if hasattr(value, "strftime") else ""


def text_of(value: object) -> str:
    return "" if value is None else str(value)
