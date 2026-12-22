from __future__ import annotations

import pandas as pd

from Application.processing.algo.v2.records import Signal, TraceBuckets
from Application.processing.reco.common.two_way_reco_settings_profile import normalize_party_name_source as _normalize_party_name_mode

from .row_audit_fields import AUDIT_COLUMNS, blank_audit_columns, build_audit_columns, build_status_detail_summary
from .doc_types import books_doc_type
from .amendment_matching import format_two_b_months

TAX_BASIS_AUDIT_COLUMNS = ["Tax Basis Type", "Supplied Total Tax", "Tax Head Sum", "Tax Variance", "Selected Tax Basis"]
from .trace_formatter import (
    TRACE_COLUMN_BEYOND_TOL,
    TRACE_COLUMN_EXACT,
    TRACE_COLUMN_WITHIN_TOL,
    render_trace_columns,
    resolve_display_tier,
)

STATUS_EXACT = "Exact"
STATUS_STRONG = "Strong"
STATUS_PROBABLE = "Probable"
STATUS_MISMATCH = "Mismatch"
STATUS_BOOKS_ONLY = "In Books, Not in 2B"
STATUS_TWO_B_ONLY = "In 2B, Not in Books"
STATUS_ORDER = (STATUS_EXACT, STATUS_STRONG, STATUS_PROBABLE, STATUS_MISMATCH, STATUS_BOOKS_ONLY, STATUS_TWO_B_ONLY)
MATCH_STEP_ORDER = (
    "pass1_exact",
    "pass1_strong",
    "pass1_probable",
    "pass2_exact",
    "pass2_strong",
    "pass2_probable",
    "pass2_mismatch_rematch",
    "pass2_import",
    "pass3_reranked",
)

_BASE_FULL_RECO_COLUMNS = ["Books GSTIN", "Books Inv. No.", "Books Inv. Dt.", "Books Inv. Val.", "Books Taxbl. Val.", "Books IGST", "Books CGST", "Books SGST", "Books Cess", "2B Src", "Books Document Type", "2B Document Type", "2B GSTIN", "2B RCM", "2B ITC Avail", "2B Inv. No.", "2B Inv. Dt.", "2B Inv. Val.", "2B Taxable. Val.", "2B IGST", "2B CGST", "2B SGST", "2B Cess", "Diff. Taxbl. Val.", "Diff. IGST", "Diff. CGST", "Diff. SGST", "Diff. Cess", "3B Taxbl. Val.", "3B IGST", "3B CGST", "3B SGST", "Books_S.No.", "Status", "Status Detail", "Match Step", "ALGO TIER", "Tier Cap Reason", "ALGO SCORE", TRACE_COLUMN_EXACT, TRACE_COLUMN_WITHIN_TOL, TRACE_COLUMN_BEYOND_TOL, *AUDIT_COLUMNS]
FULL_RECO_COLUMNS = ["Books GSTIN", "Books Supplier Name", "Books Inv. No.", "Books Inv. Dt.", "Books Inv. Val.", "Books Taxbl. Val.", "Books IGST", "Books CGST", "Books SGST", "Books Cess", "2B Src", "Books Document Type", "2B Document Type", "2B GSTIN", "2B RCM", "2B ITC Avail", "2B Supplier Name", "2B Inv. No.", "2B Inv. Dt.", "2B Inv. Val.", "2B Taxable. Val.", "2B IGST", "2B CGST", "2B SGST", "2B Cess", "Diff. Taxbl. Val.", "Diff. IGST", "Diff. CGST", "Diff. SGST", "Diff. Cess", "3B Taxbl. Val.", "3B IGST", "3B CGST", "3B SGST", "Books_S.No.", "Status", "Status Detail", "Match Step", "ALGO TIER", "Tier Cap Reason", "ALGO SCORE", TRACE_COLUMN_EXACT, TRACE_COLUMN_WITHIN_TOL, TRACE_COLUMN_BEYOND_TOL, *AUDIT_COLUMNS]


def get_full_reco_columns(party_name_source: str) -> list[str]:
    mode = _normalize_party_name_mode(party_name_source)
    if mode == "both":
        columns = list(FULL_RECO_COLUMNS)
    else:
        columns = ["Books GSTIN", "Party Name", *_BASE_FULL_RECO_COLUMNS[1:]]
    columns.insert(columns.index("2B Src") + 1, "2B Month")
    return columns


def build_matched_row(
    books_row,
    two_b_row,
    status: str,
    algo_tier: str,
    score: float,
    match_step: str,
    tier_cap_reasons: list[str],
    signals: list[Signal],
    trace_buckets: TraceBuckets,
    invoice_marker_band: str,
    invoice_match_basis: str,
    inv_value_marker_band: str,
    taxable_marker_band: str,
    tax_marker_band: str,
    date_marker_band: str,
    party_name_source: str,
    *,
    status_detail_override: str | None = None,
) -> dict[str, object]:
    return make_full_row(
        books_row=books_row,
        two_b_row=two_b_row,
        status=status,
        status_detail=status_detail_override
        or build_status_detail_summary(
            books_invoice_no=text_of(books_row.get("Invoice number")).strip(),
            two_b_invoice_no=text_of(two_b_row.get("Invoice number")).strip(),
            signals=signals,
            invoice_marker_band=invoice_marker_band,
            invoice_match_basis=invoice_match_basis,
            inv_value_marker_band=inv_value_marker_band,
            taxable_marker_band=taxable_marker_band,
            tax_marker_band=tax_marker_band,
            date_marker_band=date_marker_band,
        ),
        match_step=match_step,
        algo_tier=algo_tier or status,
        tier_cap_reason=" | ".join(tier_cap_reasons),
        algo_score=score_to_display(score),
        trace_buckets=trace_buckets,
        three_b_source="2b" if status in {STATUS_EXACT, STATUS_STRONG} else "least",
        party_name_mode=_normalize_party_name_mode(party_name_source),
        books_name=text_of(books_row.get("Supplier name")).strip(),
        two_b_name=text_of(two_b_row.get("Supplier name")).strip(),
        audit_columns=build_audit_columns(
            invoice_marker_band=invoice_marker_band,
            invoice_match_basis=invoice_match_basis,
            inv_value_marker_band=inv_value_marker_band,
            taxable_marker_band=taxable_marker_band,
            tax_marker_band=tax_marker_band,
            date_marker_band=date_marker_band,
        ),
    )

def build_unmatched_row(
    books_row: dict[str, object] | None,
    two_b_row: dict[str, object] | None,
    status: str,
    best_score: float,
    party_name_source: str,
) -> dict[str, object]:
    return make_full_row(
        books_row=books_row,
        two_b_row=two_b_row,
        status=status,
        status_detail="No accepted 2B candidate" if status == STATUS_BOOKS_ONLY else "No accepted books candidate",
        match_step="",
        algo_tier=resolve_display_tier(status),
        tier_cap_reason="",
        algo_score=score_to_display(best_score),
        trace_buckets=TraceBuckets(),
        three_b_source="",
        party_name_mode=_normalize_party_name_mode(party_name_source),
        books_name=text_of((books_row or {}).get("Supplier name")).strip(),
        two_b_name=text_of((two_b_row or {}).get("Supplier name")).strip(),
        audit_columns=blank_audit_columns(),
    )


def make_full_row(
    *,
    books_row: dict[str, object] | None,
    two_b_row: dict[str, object] | None,
    status: str,
    status_detail: str,
    match_step: str,
    algo_tier: str,
    tier_cap_reason: str,
    algo_score: float,
    trace_buckets: TraceBuckets,
    three_b_source: str,
    party_name_mode: str,
    books_name: str,
    two_b_name: str,
    audit_columns: dict[str, object],
) -> dict[str, object]:
    books_row, two_b_row = books_row or {}, two_b_row or {}
    books_value = lambda column: number_of(books_row.get(column))
    two_b_value = lambda column: number_of(two_b_row.get(column))
    exact_text, within_tol_text, beyond_tol_text = render_trace_columns(trace_buckets)
    return {
        "Books GSTIN": text_of(books_row.get("Supplier GSTIN")).strip().upper(),
        **_party_name_cells(books_name, two_b_name, party_name_mode, "Books Supplier Name", "2B Supplier Name"),
        "Books Inv. No.": text_of(books_row.get("Invoice number")).strip(),
        "Books Inv. Dt.": format_date(books_row.get("Invoice Date")),
        "Books Inv. Val.": value_or_blank(books_row.get("Invoice Value")),
        "Books Taxbl. Val.": value_or_blank(books_row.get("Taxable value")),
        "Books IGST": value_or_blank(books_row.get("IGST")),
        "Books CGST": value_or_blank(books_row.get("CGST")),
        "Books SGST": value_or_blank(books_row.get("SGST")),
        "Books Cess": value_or_blank(books_row.get("Cess")),
        "Books Total Tax": _effective_total_tax(books_row),
        "2B Src": text_of(two_b_row.get("source")).strip().upper(),
        "2B Month": text_of(two_b_row.get("_2b_month")).strip() or format_two_b_months(two_b_row.get("Period")),
        "Books Document Type": books_doc_type(books_row) if books_row else "",
        "2B Document Type": "",
        "2B GSTIN": text_of(two_b_row.get("Supplier GSTIN")).strip().upper(),
        "2B RCM": text_of(two_b_row.get("2B RCM")),
        "2B ITC Avail": text_of(two_b_row.get("2B ITC Avail")),
        "2B Inv. No.": text_of(two_b_row.get("Invoice number")).strip(),
        "2B Inv. Dt.": format_date(two_b_row.get("Invoice Date")),
        "2B Inv. Val.": value_or_blank(two_b_row.get("Invoice Value")),
        "2B Taxable. Val.": value_or_blank(two_b_row.get("Taxable value")),
        "2B IGST": value_or_blank(two_b_row.get("IGST")),
        "2B CGST": value_or_blank(two_b_row.get("CGST")),
        "2B SGST": value_or_blank(two_b_row.get("SGST")),
        "2B Cess": value_or_blank(two_b_row.get("Cess")),
        "2B Total Tax": _tax_total(two_b_row),
        "Diff. Taxbl. Val.": diff_value(books_row, two_b_row, "Taxable value"),
        "Diff. IGST": diff_value(books_row, two_b_row, "IGST"),
        "Diff. CGST": diff_value(books_row, two_b_row, "CGST"),
        "Diff. SGST": diff_value(books_row, two_b_row, "SGST"),
        "Diff. Cess": diff_value(books_row, two_b_row, "Cess"),
        "3B Taxbl. Val.": pick_three_b_value(books_value("Taxable value"), two_b_value("Taxable value"), three_b_source),
        "3B IGST": pick_three_b_value(books_value("IGST"), two_b_value("IGST"), three_b_source),
        "3B CGST": pick_three_b_value(books_value("CGST"), two_b_value("CGST"), three_b_source),
        "3B SGST": pick_three_b_value(books_value("SGST"), two_b_value("SGST"), three_b_source),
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
        **dict(audit_columns or {}),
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
                "3B Taxbl. Val.": sum_column(filtered, "3B Taxbl. Val."),
                "3B IGST": sum_column(filtered, "3B IGST"),
                "3B CGST": sum_column(filtered, "3B CGST"),
                "3B SGST": sum_column(filtered, "3B SGST"),
            }
        )
    return pd.DataFrame(rows)


def match_step_sort_key(value: object) -> int:
    text = text_of(value).strip()
    return MATCH_STEP_ORDER.index(text) if text in MATCH_STEP_ORDER else len(MATCH_STEP_ORDER)


def score_to_display(value: object) -> float:
    try:
        numeric = float(value or 0.0)
    except Exception:
        numeric = 0.0
    return round(max(0.0, numeric), 2)


def choose_party_names(books_row: dict[str, object], two_b_row: dict[str, object], source: str) -> tuple[str, str]:
    books_name = text_of(books_row.get("Supplier name")).strip()
    two_b_name = text_of(two_b_row.get("Supplier name")).strip()
    mode = _normalize_party_name_mode(source)
    if mode == "both":
        return books_name, two_b_name
    chosen = two_b_name or books_name if mode == "portal" else books_name or two_b_name
    return chosen, chosen


def _party_name_cells(books_name: str, portal_name: str, mode: str, books_label: str, portal_label: str) -> dict[str, object]:
    if mode == "both":
        return {
            books_label: books_name or (f"{portal_name} (from 2B)" if portal_name else ""),
            portal_label: portal_name or (f"{books_name} (from Books)" if books_name else ""),
        }
    return {
        "Party Name": portal_name or books_name if mode == "portal" else books_name or portal_name,
    }


def pick_three_b_value(books_value: float, two_b_value: float, source: str) -> float:
    source = str(source or "").strip().lower()
    if not source:
        return None
    return round2(books_value if source == "books" else two_b_value if source == "2b" else min(books_value, two_b_value))


def format_date(value: object) -> str:
    if hasattr(value, "strftime"):
        try:
            return value.strftime("%d-%m-%Y")
        except Exception:
            return text_of(value).strip()
    return text_of(value).strip()


def diff_value(left_row: dict[str, object], right_row: dict[str, object], column: str) -> float | None:
    if column not in left_row and column not in right_row:
        return None
    if text_of(left_row.get(column)).strip() == "" and text_of(right_row.get(column)).strip() == "":
        return None
    return round2(number_of(left_row.get(column)) - number_of(right_row.get(column)))


def sum_column(df: pd.DataFrame, column: str) -> float:
    return 0.0 if df.empty or column not in df.columns else round2(pd.to_numeric(df[column], errors="coerce").fillna(0.0).sum())


def value_or_blank(value: object) -> float | None:
    return None if text_of(value).strip() == "" else round2(value)


def _tax_total(row: dict[str, object]) -> float | None:
    if not row:
        return None
    return round2(sum(number_of(row.get(column)) for column in ("IGST", "CGST", "SGST", "Cess")))


def _effective_total_tax(row: dict[str, object]) -> float | None:
    if not row:
        return None
    value = row.get("_authoritative_total_tax")
    return round2(value) if text_of(value).strip() else _tax_total(row)


def _tax_basis_audit(row: dict[str, object]) -> dict[str, object]:
    basis_type = text_of(row.get("_tax_basis_type"))
    selected = "Total Tax" if basis_type in {"total_tax_only", "conflict_total_tax"} else ("Tax heads" if basis_type else "")
    return {
        "Tax Basis Type": basis_type,
        "Supplied Total Tax": value_or_blank(row.get("Total Tax")),
        "Tax Head Sum": value_or_blank(row.get("_tax_head_sum")),
        "Tax Variance": value_or_blank(row.get("_tax_basis_variance")),
        "Selected Tax Basis": selected,
    }


def number_of(value: object) -> float:
    return round2(value)


def round2(value: object) -> float:
    try:
        return round(float(value or 0.0), 2)
    except Exception:
        return 0.0


def text_of(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):  # type: ignore[arg-type]
            return ""
    except Exception:
        pass
    return str(value)
