from __future__ import annotations

from typing import Any

from Application.processing.reco.purchase_2b.score_weights import build_purchase_reco_score_weights
from Application.processing.reco.common.two_way_reco_defaults import (
    RECO_EXCEL_OPTIONS,
    TWO_WAY_RECO_CANONICAL_DEFAULTS,
    TWO_WAY_RECO_DOCUMENT_TYPE_MATCH_DEFAULT,
    TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT,
    TWO_WAY_RECO_PARTYWISE_RECO_MODE_DEFAULT,
    TWO_WAY_RECO_VARIANCE_COLOR_MODE_DEFAULT,
)

TWO_WAY_RECO_PROFILE_ID = "two_way_reco"
THREE_WAY_RECO_PROFILE_ID = "three_way_reco"
RECO_SETTINGS_SCHEMA_VERSION = 1
RECO_SETTINGS_STORAGE_KEY = "reco_settings_profiles"
RECO_SETTINGS_ADVANCED_OPEN_KEY = "reco_settings_advanced_open"

SUPPORTED_TWO_WAY_RECO_KINDS = (
    "purchase_vs_2b",
    "gstr8a_vs_2b",
    "sales_vs_gstr1",
    "random_reco",
    "outward_vs_ewb_einv",
)

TWO_WAY_RECO_DEFAULTS: dict[str, object] = dict(TWO_WAY_RECO_CANONICAL_DEFAULTS)


def normalize_party_name_source(value: object) -> str:
    text = str(value or TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT).strip().lower()
    if text == "books":
        return text
    if text in {"portal", "2b", "gstr1", "gstr2b"}:
        return "portal"
    if text in {"both", "mixed", "keep both", "keep_both"}:
        return "both"
    return TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT


def normalize_document_type_match_mode(value: object) -> str:
    text = str(value or TWO_WAY_RECO_DOCUMENT_TYPE_MATCH_DEFAULT).strip().lower()
    if text == "consider":
        return "dont_consider"
    if text in {"dont_consider", "ignore", "skip"}:
        return "dont_consider"
    return TWO_WAY_RECO_DOCUMENT_TYPE_MATCH_DEFAULT


def normalize_partywise_reco_mode(value: object) -> str:
    text = str(value or TWO_WAY_RECO_PARTYWISE_RECO_MODE_DEFAULT).strip().lower()
    if text == "full_formulas":
        return text
    if text in {"static", "static_values", "without_formulas"}:
        return "static_values"
    if text in {"skip", "none", "do_not_create", "not_needed"}:
        return "do_not_create"
    return TWO_WAY_RECO_PARTYWISE_RECO_MODE_DEFAULT


def normalize_variance_color_mode(value: object) -> str:
    text = str(value or TWO_WAY_RECO_VARIANCE_COLOR_MODE_DEFAULT).strip().lower()
    if text in {"no_colors", "none", "plain", "fast"}:
        return "no_colors"
    return TWO_WAY_RECO_VARIANCE_COLOR_MODE_DEFAULT


def normalize_two_way_reco_kind(reco_kind: str) -> str:
    text = str(reco_kind or "").strip().lower()
    if text not in SUPPORTED_TWO_WAY_RECO_KINDS:
        raise ValueError(f"Unsupported two-way reco kind: {reco_kind}")
    return text


def build_two_way_reco_settings_payload(settings: dict[str, Any], reco_kind: str, effective_settings: dict[str, object], *, advanced_open: bool) -> dict[str, Any]:
    normalized_kind = normalize_two_way_reco_kind(reco_kind)
    return {
        "profile_id": TWO_WAY_RECO_PROFILE_ID,
        "reco_kind": normalized_kind,
        "schema_version": RECO_SETTINGS_SCHEMA_VERSION,
        "effective_settings": effective_settings,
        "ui_schema": build_two_way_reco_ui_schema(normalized_kind),
        "score_weights": build_purchase_reco_score_weights(include_import_boost=normalized_kind == "purchase_vs_2b"),
        "advanced_open": bool(advanced_open),
    }


def build_two_way_reco_ui_schema(reco_kind: str) -> dict[str, Any]:
    normalized_kind = normalize_two_way_reco_kind(reco_kind)
    pass2_section = _build_compact_pass2_section(normalized_kind)
    export_layout = "grid_2" if normalized_kind in {"purchase_vs_2b", "gstr8a_vs_2b"} else "stack"
    include_keys = {"purchase_vs_2b": "purchase_reco_include_source_only_sheets", "gstr8a_vs_2b": "eight_a_reco_include_source_only_sheets", "sales_vs_gstr1": "sales_reco_include_source_only_sheets"}
    include_labels = {"purchase_vs_2b": "In books, not in 2B & vv", "gstr8a_vs_2b": "In 8A, not in 2B & vv", "sales_vs_gstr1": "In books, not in GSTR 1 & vv"}
    return {
        "basic_sections": [
            {
                "id": "export_settings",
                "kind": "field_group",
                "title": "Settings",
                "layout": export_layout,
                "fields": [
                    {
                        "id": "export_party_name_source",
                        "kind": "select_field",
                        "label": "Party name on export",
                        "options": [
                            {"value": "books", "label": _party_label(normalized_kind, "books")},
                            {"value": "portal", "label": _party_label(normalized_kind, "portal")},
                            {"value": "both", "label": "Keep both"},
                        ],
                    },
                    {
                        "id": "partywise_reco_mode",
                        "kind": "select_field",
                        "label": "Partywise Reco",
                        "options": [
                            {"value": "full_formulas", "label": "Full formulas"},
                            {"value": "static_values", "label": "Static values"},
                            {"value": "do_not_create", "label": "Do not create"},
                        ],
                    },
                    _variance_color_field(),
                    *_export_column_fields(normalized_kind),
                    *_document_type_status_fields(normalized_kind),
                    *([{
                        "id": "unmatched_sheets_mode",
                        "kind": "select_field",
                        "label": "Unmatched sheets",
                        "options": [{"value": value, "label": label} for value, label in (("separate", "Separate"), ("combined", "Combined"), ("both", "Both"), ("none", "None"))],
                    }, *(_purchase_validation_fields(normalized_kind) if normalized_kind == "purchase_vs_2b" else [])] if normalized_kind in {"purchase_vs_2b", "gstr8a_vs_2b"} else [{
                        "id": "include_group",
                        "kind": "exclude_inline",
                        "label": "Include",
                        "items": [{
                            "id": include_keys[normalized_kind],
                            "label": include_labels[normalized_kind],
                            "binding": [include_keys[normalized_kind]],
                        }],
                    }] if normalized_kind == "sales_vs_gstr1" else []),
                    *([{
                        "id": "exclude_group",
                        "kind": "exclude_inline",
                        "label": "Exclude",
                        "items": [
                            {"id": "purchase_reco_exclude_rcm", "label": "RCM", "binding": ["purchase_reco_exclude_rcm"]},
                            {"id": "purchase_reco_exclude_ineligible", "label": "Ineligible ITC", "binding": ["purchase_reco_exclude_ineligible"]},
                        ],
                    }] if normalized_kind != "gstr8a_vs_2b" else []),
                    *(_purchase_validation_fields(normalized_kind) if normalized_kind != "purchase_vs_2b" else []),
                    *_excel_formatting_fields(),
                ],
            },
            {
                "id": "probable_tolerances",
                "kind": "field_group",
                "title": "Tolerances (for Probable Matches)",
                "layout": "grid_2",
                "fields": [
                    _field("pass1_tax_probable_tol", "Tax Value (Rs)", "number", minimum=0),
                    _field("pass1_taxable_probable_tol", "Taxable Value (Rs)", "number", minimum=0),
                    _field("pass1_doc_value_probable_tol", "Doc. Value (Rs)", "number", minimum=0),
                    _field("pass1_date_probable_tol_days", "Doc. Date (days)", "integer", minimum=0),
                    _field("pass1_doc_number_probable_percent", "Document No. (%)", "number", minimum=0, maximum=100),
                ],
                "checkboxes": [
                    {"id": "cleanup_doc_number", "kind": "checkbox_group", "label": "Cleanup Document No.", "binding": ["cleanup_doc_ignore_leading_zeros", "cleanup_doc_ignore_fy_suffix"]},
                    *(_purchase_books_raw_checkbox(normalized_kind)),
                ],
            },
        ],
        "advanced_sections": [
            {
                "id": "pass1_matrix",
                "kind": "tier_matrix",
                "title": "1st Pass",
                "columns": ["Exact", "Strong", "Probable", "Mismatch"],
                "rows": [
                    {"label": "Invoice No.", "cells": [{"kind": "text", "value": "Normalise"}, {"kind": "text", "value": "Cleanup"}, {"kind": "field", "field_id": "pass1_doc_number_probable_percent", "field_kind": "percentage", "suffix": "%"}, {"kind": "text", "value": "No match"}]},
                    _matrix_row("Invoice Date", "pass1_date_exact_tol_days", "pass1_date_strong_tol_days", "pass1_date_probable_tol_days", "days", prefix=""),
                    _matrix_row("Invoice Val.", "pass1_doc_value_exact_tol", "pass1_doc_value_strong_tol", "pass1_doc_value_probable_tol", "Rs"),
                    _matrix_row("Taxable Val.", "pass1_taxable_exact_tol", "pass1_taxable_strong_tol", "pass1_taxable_probable_tol", "Rs"),
                    _matrix_row("Taxes", "pass1_tax_exact_tol", "pass1_tax_strong_tol", "pass1_tax_probable_tol", "Rs"),
                ],
            },
            {
                "id": "cleanup",
                "kind": "field_group",
                "title": "Invoice Number Cleanup",
                "layout": "stack",
                "fields": [
                    _field("cleanup_doc_ignore_leading_zeros", "Ignore leading zeros", "boolean"),
                    _field("cleanup_doc_ignore_fy_suffix", "Ignore FY patterns", "boolean"),
                    _field("cleanup_doc_short_length", "Short invoice length", "integer", minimum=0, width="short_inline"),
                ],
            },
            {
                "id": "advanced_export",
                "kind": "field_group",
                "title": "Settings",
                "layout": "stack",
                "fields": [
                    {
                        "id": "export_party_name_source",
                        "kind": "select_field",
                        "label": "Party name on export",
                        "options": [
                            {"value": "books", "label": _party_label(normalized_kind, "books")},
                            {"value": "portal", "label": _party_label(normalized_kind, "portal")},
                            {"value": "both", "label": "Keep both"},
                        ],
                    },
                    *_document_type_status_fields(normalized_kind),
                    {
                        "id": "partywise_reco_mode",
                        "kind": "select_field",
                        "label": "Partywise Reco",
                        "options": [
                            {"value": "full_formulas", "label": "Full formulas"},
                            {"value": "static_values", "label": "Static values"},
                            {"value": "do_not_create", "label": "Do not create"},
                        ],
                    },
                    _variance_color_field(),
                    *([{
                        "id": "exclude_group",
                        "kind": "exclude_inline",
                        "label": "Exclude",
                        "items": [
                            {"id": "purchase_reco_exclude_rcm", "label": "RCM", "binding": ["purchase_reco_exclude_rcm"]},
                            {"id": "purchase_reco_exclude_ineligible", "label": "Ineligible", "binding": ["purchase_reco_exclude_ineligible"]},
                        ],
                    }] if normalized_kind != "gstr8a_vs_2b" else []),
                ],
            },
            *([{
                "id": "amendment_export",
                "kind": "field_group",
                "title": "Workbook Export",
                "layout": "stack",
                "fields": [_field("hide_empty_amendment_columns", "Hide amendment columns when none are present", "boolean")],
            }] if normalized_kind in {"purchase_vs_2b", "gstr8a_vs_2b"} else []),
            # Stable id retained for saved UI state; the visual layout is compact.
            {"id": "pass2_matrix", **pass2_section},
            {"id": "pass3", "kind": "checkbox_group", "title": "3rd Pass", "fields": [_field("pass3_pan_wise_match", "PAN wise match", "boolean", disabled=True), _field("pass3_enable_rerank", "Rerank", "boolean"), _field("pass3_enable_orphan_clustering", "Orphan cluster", "boolean")]},
        ],
    }


def _field(field_id: str, label: str, kind: str, **extra: Any) -> dict[str, Any]:
    payload = {"id": field_id, "label": label, "kind": kind}
    payload.update(extra)
    return payload


def _variance_color_field() -> dict[str, object]:
    return {
        "id": "variance_color_mode",
        "kind": "select_field",
        "label": "Variances - Colorful",
        "options": [
            {"value": "default_colors", "label": "Default colors"},
            {"value": "custom", "label": "Custom", "disabled": True, "description": "Coming soon"},
            {"value": "no_colors", "label": "No colors (fast export)"},
        ],
    }


def _excel_formatting_fields() -> list[dict[str, Any]]:
    return [
        _field(key, label, "select_field", presentation="segmented",
               options=[{"value": value, "label": option} for value, option in RECO_EXCEL_OPTIONS[key].items()])
        for key, label in (
            ("match_status_color_scope", "Match status colours"),
            ("negative_amount_format", "Negative amount format"),
            ("negative_amounts_in_red", "Show negatives in red"),
        )
    ]


def _export_column_fields(reco_kind: str) -> list[dict[str, object]]:
    if reco_kind == "outward_vs_ewb_einv":
        return []
    items = [
        {"id": "show_match_step", "label": "Match Step", "binding": ["show_match_step"]},
        {"id": "show_algo_score", "label": "Algo Score", "binding": ["show_algo_score"]},
    ]
    if reco_kind == "purchase_vs_2b":
        items.append({"id": "show_suggested_3b", "label": "Suggested 3B columns", "binding": ["show_suggested_3b"]})
    return [{"id": "show_export_columns", "kind": "exclude_inline", "label": "Show", "items": items}]


def _document_type_status_fields(reco_kind: str) -> list[dict[str, object]]:
    if reco_kind not in {"purchase_vs_2b", "gstr8a_vs_2b"}:
        return []
    return [
        {
            "id": "purchase_document_type_status",
            "kind": "select_field",
            "label": "Doc type grouping",
            "static_value": "supported",
            "disabled": True,
            "options": [
                {"value": "supported", "label": "B2B, Credit Note, Debit Note"},
                {"value": "others", "label": "Others — WIP", "disabled": True},
            ],
        }
    ]


def _purchase_validation_fields(reco_kind: str) -> list[dict[str, object]]:
    if reco_kind not in {"purchase_vs_2b", "gstr8a_vs_2b"}:
        return []
    return [{
        "id": "purchase_sysgen_validation_source",
        "kind": "select_field",
        "label": "Validate with",
        "options": [
            {"value": "none", "label": "None"},
            {"value": "sysgen_gstr3b", "label": "SysGen GSTR 3B"},
        ],
    }]


def _purchase_books_raw_checkbox(reco_kind: str) -> list[dict[str, object]]:
    if reco_kind != "purchase_vs_2b":
        return []
    return [{
        "id": "purchase_reco_preserve_original_books_import",
        "kind": "checkbox_group",
        "label": "Preserve original Books import",
        "binding": ["purchase_reco_preserve_original_books_import"],
    }]


def _matrix_row(label: str, exact_id: str, strong_id: str, probable_id: str, suffix: str, *, prefix: str = "±") -> dict[str, Any]:
    return {"label": label, "cells": [{"kind": "field", "field_id": exact_id, "field_kind": "number", "suffix": suffix, "prefix": prefix}, {"kind": "field", "field_id": strong_id, "field_kind": "number", "suffix": suffix, "prefix": prefix}, {"kind": "field", "field_id": probable_id, "field_kind": "number", "suffix": suffix, "prefix": prefix}, {"kind": "text", "value": "Beyond"}]}


def _build_compact_pass2_section(reco_kind: str) -> dict[str, Any]:
    return {
        "kind": "compact_pass2",
        "title": "- Rematch mismatches by score",
        "fields": [
            _field("pass2_exact_score", "Exact", "number"),
            _field("pass2_strong_score", "Strong", "number"),
            _field("pass2_probable_score", "Probable", "number"),
            _field("pass2_mismatch_tax_diff_cutoff", "Tax diff >", "number", minimum=0, suffix="₹"),
            *([_field("pass2_import_date_tolerance_days", "Imports - Date", "integer", minimum=0, suffix="days")] if reco_kind == "purchase_vs_2b" else []),
        ],
        "note": "Any Tax diff beyond cutoff -> keep as Mismatch",
        "action": {"kind": "score_weights_action", "label": "Score weights"},
    }


def _party_label(reco_kind: str, option: str) -> str:
    if reco_kind == "outward_vs_ewb_einv":
        return {"books": "Prefer comparison source", "portal": "Prefer E-Way Bill"}.get(option, "Keep both")
    if option == "books":
        if reco_kind == "gstr8a_vs_2b":
            return "8A, if not 2B"
        return "Books, if not GSTR 1" if reco_kind == "sales_vs_gstr1" else "Books, if not 2B"
    if option == "portal":
        if reco_kind == "gstr8a_vs_2b":
            return "2B, if not 8A"
        return "GSTR 1, if not books" if reco_kind == "sales_vs_gstr1" else "2B, if not books"
    return "Keep both"


__all__ = [
    "RECO_SETTINGS_ADVANCED_OPEN_KEY",
    "RECO_SETTINGS_SCHEMA_VERSION",
    "RECO_SETTINGS_STORAGE_KEY",
    "SUPPORTED_TWO_WAY_RECO_KINDS",
    "THREE_WAY_RECO_PROFILE_ID",
    "TWO_WAY_RECO_DEFAULTS",
    "TWO_WAY_RECO_PROFILE_ID",
    "build_two_way_reco_settings_payload",
    "build_two_way_reco_ui_schema",
    "normalize_document_type_match_mode",
    "normalize_party_name_source",
    "normalize_partywise_reco_mode",
    "normalize_variance_color_mode",
    "normalize_two_way_reco_kind",
]
