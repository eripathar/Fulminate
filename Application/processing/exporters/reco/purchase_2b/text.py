"""Purchase export row shaping and text rendering."""

from __future__ import annotations

import pandas as pd

from Application.processing.reco.purchase_2b.full_reco_rows import STATUS_BOOKS_ONLY, STATUS_TWO_B_ONLY
from Application.processing.reco.purchase_2b.row_audit_fields import IDENTICAL_TWO_B_NOTE

_EXPORTED_TRAILING_COLUMNS = [
    "Match Step",
    "Algo Tier",
    "Algo Score",
    "Matches",
    "Variances",
]
_UNMATCHED_STATUSES = {STATUS_BOOKS_ONLY, STATUS_TWO_B_ONLY}


def build_export_full_reco(df_full: pd.DataFrame, *, show_match_step: bool = False, show_algo_score: bool = False, show_suggested_3b: bool = False, purchase_document_columns: bool = True, annual_8a_export: bool = False) -> pd.DataFrame:
    source_columns = list(df_full.columns)
    if "Books_S.No." in source_columns:
        prefix_columns = source_columns[: source_columns.index("Books_S.No.") + 1]
    else:
        prefix_columns = list(source_columns)
    audit_columns = [column for column in source_columns if column.startswith(("8A ", "Actual 8A ")) or column == "Audit Note"]
    audit_columns = [column for column in audit_columns if column not in prefix_columns]
    export_columns = [*prefix_columns, *_EXPORTED_TRAILING_COLUMNS, *audit_columns]
    records = []
    for row in df_full.to_dict("records"):
        export_row = {column: row.get(column, "") for column in prefix_columns}
        export_row.update(
            {
                "Match Step": _text(row.get("Match Step")),
                "Algo Tier": _text(row.get("ALGO TIER")),
                "Algo Score": _rounded_score(row.get("ALGO SCORE")),
                "Matches": _build_matches_text(row),
                "Variances": _build_issues_text(row),
            }
        )
        export_row.update({column: row.get(column, "") for column in audit_columns})
        records.append(export_row)
    result = pd.DataFrame(records, columns=export_columns)
    drop = ([] if show_match_step else ["Match Step"]) + ([] if show_algo_score else ["Algo Score"])
    three_b = ["3B Taxbl. Val.", "3B IGST", "3B CGST", "3B SGST"]
    if not show_suggested_3b:
        drop.extend(three_b)
    if purchase_document_columns:
        drop.append("2B Document Type")
    if annual_8a_export and "Books_S.No." in result and not result["Books_S.No."].astype(bool).any():
        drop.append("Books_S.No.")
    if purchase_document_columns or annual_8a_export:
        result = result.rename(columns={"Algo Tier": "Match Status"})
    result = result.drop(columns=drop, errors="ignore")
    if annual_8a_export:
        result = front_8a_audit_columns(result)
    elif purchase_document_columns:
        result.insert(0, "Match Status", result.pop("Match Status"))
    if show_suggested_3b:
        result = result.rename(columns={name: f"Suggested {name}" for name in three_b})
    return result


def front_8a_audit_columns(frame: pd.DataFrame) -> pd.DataFrame:
    audit = [column for column in ("Match Status", "Matched To", "Audit Note") if column in frame]
    return frame.loc[:, [*audit, *(column for column in frame.columns if column not in audit)]]


def purchase_source_export(df: pd.DataFrame) -> pd.DataFrame:
    # These helpers still support tax calculation and audit in processing.
    # Omit them from the workbook's display columns.
    return df.drop(columns=[
        "_tax_heads_all_blank",
        "_tax_head_sum",
        "_tax_basis_variance",
        "_tax_basis_type",
        "_tax_total_only",
        "_authoritative_total_tax",
    ], errors="ignore")


def _build_matches_text(row: dict[str, object]) -> str:
    if _text(row.get("Status")) in _UNMATCHED_STATUSES:
        return "-"
    tokens = _split_tokens(row.get("exact matches"))
    tokens.extend(_extract_name_similarity_tokens(row))
    basis = _normalized_invoice_basis(row.get("Invoice Match Basis"))
    invoice_token = _match_invoice_token_for_basis(basis)
    invoice_indexes = [index for index, token in enumerate(tokens) if token.startswith("Inv. No.")]
    if invoice_token:
        if invoice_indexes:
            tokens[invoice_indexes[0]] = invoice_token
            for index in reversed(invoice_indexes[1:]):
                del tokens[index]
        else:
            tokens.append(invoice_token)
    else:
        for index in reversed(invoice_indexes):
            del tokens[index]
    if basis == "irn" and "IRN" not in tokens:
        tokens.append("IRN")
    return " | ".join(_dedupe_tokens(tokens))


def _build_issues_text(row: dict[str, object]) -> str:
    if _text(row.get("Status")) in _UNMATCHED_STATUSES:
        return ""
    books_parts: list[str] = []
    two_b_parts: list[str] = []
    for books_text, two_b_text in _issue_field_pairs(row):
        books_parts.append(books_text)
        two_b_parts.append(two_b_text)
    for label in ("Inv. No.", "Inv. Dt."):
        books_value = _text(row.get(f"Books {label}"))
        two_b_value = _text(row.get(f"2B {label}"))
        if not books_value and two_b_value:
            books_parts.append(f"{label} missing")
        if books_value and not two_b_value:
            two_b_parts.append(f"{label} missing")
    if IDENTICAL_TWO_B_NOTE in _text(row.get("Status Detail")):
        two_b_parts.append(IDENTICAL_TWO_B_NOTE)
    lines = []
    if books_parts:
        lines.append(f"Books: {' | '.join(books_parts)}")
    if two_b_parts:
        lines.append(f"2B:    {' | '.join(two_b_parts)}")
    return "\n".join(lines)


def _match_invoice_token_for_basis(basis: str) -> str:
    mapping = {
        "raw": "Inv. No.",
        "normalized": "Inv. No.(norm)",
        "cleanup": "Inv. No.(cleaned)",
        "cleanup_leading_zeros": "Inv. No.(0s-cleaned)",
        "cleanup_fy": "Inv. No.(fy-cleaned)",
        "probable_fuzzy": "Inv. No.(fuzzy)",
    }
    return mapping.get(str(basis or "").strip().lower(), "")


def _normalized_invoice_basis(value: object) -> str:
    basis = _text(value).lower()
    mapping = {
        "raw": "raw",
        "normalise": "normalized",
        "cleanup": "cleanup",
        "cleanup - fy": "cleanup_fy",
        "cleanup - leading zeros": "cleanup_leading_zeros",
        "cleanup - suffix/prefix": "cleanup_suffix_prefix",
        "probable - fuzzy": "probable_fuzzy",
        "irn": "irn",
        "no match": "no_match",
    }
    return mapping.get(basis, basis)


def _split_tokens(value: object) -> list[str]:
    return [part.strip() for part in _text(value).split("|") if part.strip()]


def _dedupe_tokens(tokens: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        ordered.append(token)
    return ordered


def _extract_name_similarity_tokens(row: dict[str, object]) -> list[str]:
    tokens: list[str] = []
    for source in ("within tolerance", "beyond tolerance"):
        for token in _split_tokens(row.get(source)):
            clean = str(token or "").replace("(context)", "").replace("  ", " ").strip()
            if clean.startswith("Name "):
                tokens.append(clean)
    return tokens


def _issue_field_pairs(row: dict[str, object]) -> list[tuple[str, str]]:
    groups = [
        ("Books Document Type", "2B Document Type", "Doc. Type"),
        ("Books Inv. No.", "2B Inv. No.", "Inv. No."),
        ("Books Inv. Val.", "2B Inv. Val.", "Inv. Val."),
        ("Books Taxbl. Val.", "2B Taxable. Val.", "Taxbl. Val."),
        ("Books IGST", "2B IGST", "IGST"),
        ("Books CGST", "2B CGST", "CGST"),
        ("Books SGST", "2B SGST", "SGST"),
        ("Books Cess", "2B Cess", "Cess"),
        ("Books Inv. Dt.", "2B Inv. Dt.", "Inv. Dt."),
    ]
    pairs: list[tuple[str, str]] = []
    for left_key, right_key, label in groups:
        left = row.get(left_key)
        right = row.get(right_key)
        if label in ("Doc. Type", "Inv. No.", "Inv. Dt."):
            left_text = _text(left)
            right_text = _text(right)
            if left_text and right_text and left_text != right_text:
                pairs.append((f"{label} {left_text}", f"{label} {right_text}"))
            continue
        left_value = _numeric_or_none(left)
        right_value = _numeric_or_none(right)
        if _numbers_differ(left_value, right_value):
            pairs.append(
                (
                    f"{label}: {_format_rupee_text(left_value)}",
                    f"{label}: {_format_rupee_text(right_value)}",
                )
            )
    return pairs


def _rounded_score(value: object) -> int:
    numeric = _numeric_or_none(value)
    if numeric is None:
        return 0
    return int(round(numeric))


def _format_rupee_text(value: object) -> str:
    numeric = _numeric_or_none(value)
    if numeric is None:
        return ""
    rounded = round(numeric, 2)
    sign = "-" if rounded < 0 else ""
    absolute = abs(rounded)
    integer_part = int(absolute)
    grouped_integer = _format_indian_int(integer_part)
    if round(absolute - integer_part, 2) == 0:
        return f"{sign}₹{grouped_integer}"
    decimal_part = f"{absolute:.2f}".split(".", 1)[1]
    return f"{sign}₹{grouped_integer}.{decimal_part}"


def _format_indian_int(value: int) -> str:
    sign = "-" if value < 0 else ""
    digits = str(abs(int(value)))
    if len(digits) <= 3:
        return f"{sign}{digits}"
    head = digits[-3:]
    tail = digits[:-3]
    groups: list[str] = []
    while tail:
        groups.append(tail[-2:])
        tail = tail[:-2]
    return f"{sign}{','.join(reversed(groups))},{head}"


def _numeric_or_none(value: object) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    try:
        return float(value)
    except Exception:
        return None


def _numbers_differ(left: float | None, right: float | None) -> bool:
    if left is None and right is None:
        return False
    if left is None or right is None:
        return True
    return round(left - right, 2) != 0


def _text(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    return str(value).strip()
