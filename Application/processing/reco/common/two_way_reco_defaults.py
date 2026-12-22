from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields

from Application.processing.algo.v2.defaults import (
    DEFAULT_DATE_EXACT_TOL_DAYS,
    DEFAULT_DATE_PROBABLE_TOL_DAYS,
    DEFAULT_DATE_STRONG_TOL_DAYS,
    DEFAULT_DATE_TOLERANCE_DAYS,
    DEFAULT_EXACT_SCORE,
    DEFAULT_FUZZY_INV_THRESHOLD,
    DEFAULT_INV_VALUE_EXACT_TOL,
    DEFAULT_INV_VALUE_PROBABLE_TOL,
    DEFAULT_INV_VALUE_STRONG_TOL,
    DEFAULT_NAME_SIM_HIGH,
    DEFAULT_NAME_SIM_LOW,
    DEFAULT_SUPPLIER_BUCKET_THRESHOLD,
    DEFAULT_PROBABLE_SCORE,
    DEFAULT_SECOND_PASS_USE_MISMATCH,
    DEFAULT_SECOND_PASS_USE_PROBABLE,
    DEFAULT_SHORT_INV_MAX_LEN,
    DEFAULT_STRONG_SCORE,
    DEFAULT_TAX_AMOUNT_TOL,
    DEFAULT_TAXABLE_EXACT_TOL,
    DEFAULT_TAXABLE_PROBABLE_TOL,
    DEFAULT_TAXABLE_STRONG_TOL,
    DEFAULT_TAX_EXACT_TOL,
    DEFAULT_TAX_PROBABLE_TOL,
    DEFAULT_TAX_STRONG_TOL,
    DEFAULT_TWO_PASS_MIN_SCORE_DELTA,
    DEFAULT_VALUE_TIER_LARGE_MIN,
    DEFAULT_VALUE_TIER_LARGE_PCT_TOL,
    DEFAULT_VALUE_TIER_MID_PCT_TOL,
    DEFAULT_VALUE_TIER_SMALL_ABS_TOL,
    DEFAULT_VALUE_TIER_SMALL_MAX,
    DEFAULT_VALUE_TIER_SMALL_PCT_TOL,
)

TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT = "both"
TWO_WAY_RECO_DOCUMENT_TYPE_MATCH_DEFAULT = "dont_consider"
TWO_WAY_RECO_PARTYWISE_RECO_MODE_DEFAULT = "static_values"
TWO_WAY_RECO_VARIANCE_COLOR_MODE_DEFAULT = "default_colors"

RECO_EXCEL_OPTIONS = {
    "match_status_color_scope": {"none": "None", "column": "Column", "row": "Entire row"},
    "negative_amount_format": {"minus": "− Symbol", "brackets": "(Brackets)"},
    "negative_amounts_in_red": {"off": "Off", "on": "On"},
}


@dataclass(frozen=True)
class RecoExcelFormatting:
    match_status_color_scope: str = "column"
    negative_amount_format: str = "minus"
    negative_amounts_in_red: str = "on"

    @classmethod
    def from_settings(cls, settings: Mapping[str, object] | None) -> RecoExcelFormatting:
        return cls(**{
            field.name: normalize_reco_excel_option(field.name, (settings or {}).get(field.name))
            for field in fields(cls)
        })


def normalize_reco_excel_option(key: str, value: object) -> str:
    if isinstance(value, str) and value in RECO_EXCEL_OPTIONS[key]:
        return value
    return getattr(RecoExcelFormatting(), key)


TWO_WAY_RECO_CANONICAL_DEFAULTS: dict[str, object] = {
    "pass1_doc_number_probable_percent": round(DEFAULT_FUZZY_INV_THRESHOLD * 100, 2),
    "pass1_doc_value_exact_tol": DEFAULT_INV_VALUE_EXACT_TOL,
    "pass1_doc_value_strong_tol": DEFAULT_INV_VALUE_STRONG_TOL,
    "pass1_doc_value_probable_tol": DEFAULT_INV_VALUE_PROBABLE_TOL,
    "pass1_taxable_exact_tol": DEFAULT_TAXABLE_EXACT_TOL,
    "pass1_taxable_strong_tol": DEFAULT_TAXABLE_STRONG_TOL,
    "pass1_taxable_probable_tol": DEFAULT_TAXABLE_PROBABLE_TOL,
    "pass1_tax_exact_tol": DEFAULT_TAX_EXACT_TOL,
    "pass1_tax_strong_tol": DEFAULT_TAX_STRONG_TOL,
    "pass1_tax_probable_tol": DEFAULT_TAX_PROBABLE_TOL,
    "pass1_date_exact_tol_days": DEFAULT_DATE_EXACT_TOL_DAYS,
    "pass1_date_strong_tol_days": DEFAULT_DATE_STRONG_TOL_DAYS,
    "pass1_date_probable_tol_days": DEFAULT_DATE_PROBABLE_TOL_DAYS,
    "cleanup_doc_ignore_leading_zeros": True,
    "cleanup_doc_ignore_fy_suffix": True,
    "cleanup_doc_short_length": DEFAULT_SHORT_INV_MAX_LEN,
    "scoring_name_similarity_high_percent": round(DEFAULT_NAME_SIM_HIGH * 100, 2),
    "scoring_name_similarity_low_percent": round(DEFAULT_NAME_SIM_LOW * 100, 2),
    # Candidate-generation threshold; deliberately separate from name scoring.
    "supplier_bucket_threshold_percent": round(DEFAULT_SUPPLIER_BUCKET_THRESHOLD * 100, 2),
    "pass2_probable_use_scoring": DEFAULT_SECOND_PASS_USE_PROBABLE,
    "pass2_mismatch_use_scoring": DEFAULT_SECOND_PASS_USE_MISMATCH,
    "pass2_exact_score": 24.0,
    "pass2_strong_score": 19.0,
    "pass2_probable_score": 15.0,
    "pass2_mismatch_tax_diff_cutoff": 10.0,
    "pass2_import_date_tolerance_days": 30,
    "pass3_enable_rerank": False,
    "pass3_enable_orphan_clustering": True,
    "export_party_name_source": TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT,
    "document_type_match_mode": TWO_WAY_RECO_DOCUMENT_TYPE_MATCH_DEFAULT,
    "partywise_reco_mode": TWO_WAY_RECO_PARTYWISE_RECO_MODE_DEFAULT,
    "variance_color_mode": TWO_WAY_RECO_VARIANCE_COLOR_MODE_DEFAULT,
    **vars(RecoExcelFormatting()),
    "purchase_reco_exclude_rcm": False,
    "purchase_reco_exclude_ineligible": False,
    "purchase_sysgen_validation_source": "none",
    "purchase_reco_preserve_original_books_import": False,
    "purchase_reco_include_source_only_sheets": True,
    "unmatched_sheets_mode": "separate",
    "show_match_step": False,
    "show_algo_score": False,
    "show_suggested_3b": False,
    "hide_empty_amendment_columns": True,
    "eight_a_reco_include_source_only_sheets": True,
    "sales_reco_include_source_only_sheets": True,
}

TWO_WAY_PURCHASE_ALGO_DEFAULTS: dict[str, object] = {
    "pass1_inv_no_probable_percent": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_doc_number_probable_percent"],
    "pass1_inv_value_exact_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_doc_value_exact_tol"],
    "pass1_inv_value_strong_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_doc_value_strong_tol"],
    "pass1_inv_value_probable_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_doc_value_probable_tol"],
    "pass1_taxable_exact_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_taxable_exact_tol"],
    "pass1_taxable_strong_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_taxable_strong_tol"],
    "pass1_taxable_probable_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_taxable_probable_tol"],
    "pass1_tax_exact_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_tax_exact_tol"],
    "pass1_tax_strong_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_tax_strong_tol"],
    "pass1_tax_probable_tol": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_tax_probable_tol"],
    "pass1_date_exact_tol_days": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_date_exact_tol_days"],
    "pass1_date_strong_tol_days": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_date_strong_tol_days"],
    "pass1_date_probable_tol_days": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass1_date_probable_tol_days"],
    "cleanup_ignore_leading_zeros": TWO_WAY_RECO_CANONICAL_DEFAULTS["cleanup_doc_ignore_leading_zeros"],
    "cleanup_ignore_fy_suffix": TWO_WAY_RECO_CANONICAL_DEFAULTS["cleanup_doc_ignore_fy_suffix"],
    "cleanup_short_invoice_length": TWO_WAY_RECO_CANONICAL_DEFAULTS["cleanup_doc_short_length"],
    "name_similarity_high_percent": TWO_WAY_RECO_CANONICAL_DEFAULTS["scoring_name_similarity_high_percent"],
    "name_similarity_low_percent": TWO_WAY_RECO_CANONICAL_DEFAULTS["scoring_name_similarity_low_percent"],
    "supplier_bucket_threshold_percent": TWO_WAY_RECO_CANONICAL_DEFAULTS["supplier_bucket_threshold_percent"],
    "pass2_use_probable_scoring": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass2_probable_use_scoring"],
    "pass2_use_mismatch_scoring": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass2_mismatch_use_scoring"],
    "pass2_exact_score": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass2_exact_score"],
    "pass2_strong_score": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass2_strong_score"],
    "pass2_probable_score": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass2_probable_score"],
    "pass2_import_date_tolerance_days": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass2_import_date_tolerance_days"],
    "pass3_enable_rerank": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass3_enable_rerank"],
    "pass3_enable_orphan_clustering": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass3_enable_orphan_clustering"],
}

TWO_WAY_BOOKS_ALGO_DEFAULTS: dict[str, object] = {
    "tax_amount_tol": DEFAULT_TAX_AMOUNT_TOL,
    "date_tolerance_days": DEFAULT_DATE_TOLERANCE_DAYS,
    "fuzzy_inv_threshold": DEFAULT_FUZZY_INV_THRESHOLD,
    "strip_leading_zeros": True,
    "strip_fy_suffix": True,
    "name_sim_high": DEFAULT_NAME_SIM_HIGH,
    "name_sim_low": DEFAULT_NAME_SIM_LOW,
    "exact_score": DEFAULT_EXACT_SCORE,
    "strong_score": DEFAULT_STRONG_SCORE,
    "probable_score": DEFAULT_PROBABLE_SCORE,
    "inv_value_exact_tol": DEFAULT_INV_VALUE_EXACT_TOL,
    "inv_value_strong_tol": DEFAULT_INV_VALUE_STRONG_TOL,
    "inv_value_probable_tol": DEFAULT_INV_VALUE_PROBABLE_TOL,
    "taxable_exact_tol": DEFAULT_TAXABLE_EXACT_TOL,
    "taxable_strong_tol": DEFAULT_TAXABLE_STRONG_TOL,
    "taxable_probable_tol": DEFAULT_TAXABLE_PROBABLE_TOL,
    "tax_exact_tol": DEFAULT_TAX_EXACT_TOL,
    "tax_strong_tol": DEFAULT_TAX_STRONG_TOL,
    "tax_probable_tol": DEFAULT_TAX_PROBABLE_TOL,
    "date_exact_tol_days": DEFAULT_DATE_EXACT_TOL_DAYS,
    "date_strong_tol_days": DEFAULT_DATE_STRONG_TOL_DAYS,
    "date_probable_tol_days": DEFAULT_DATE_PROBABLE_TOL_DAYS,
    "second_pass_use_probable": DEFAULT_SECOND_PASS_USE_PROBABLE,
    "second_pass_use_mismatch": DEFAULT_SECOND_PASS_USE_MISMATCH,
    "value_tier_small_max": DEFAULT_VALUE_TIER_SMALL_MAX,
    "value_tier_large_min": DEFAULT_VALUE_TIER_LARGE_MIN,
    "value_tier_small_abs_tol": DEFAULT_VALUE_TIER_SMALL_ABS_TOL,
    "value_tier_small_pct_tol": DEFAULT_VALUE_TIER_SMALL_PCT_TOL,
    "value_tier_mid_pct_tol": DEFAULT_VALUE_TIER_MID_PCT_TOL,
    "value_tier_large_pct_tol": DEFAULT_VALUE_TIER_LARGE_PCT_TOL,
    "short_inv_max_len": DEFAULT_SHORT_INV_MAX_LEN,
    "enable_two_pass": TWO_WAY_RECO_CANONICAL_DEFAULTS["pass3_enable_rerank"],
    "two_pass_min_score_delta": DEFAULT_TWO_PASS_MIN_SCORE_DELTA,
    "enable_orphan_clustering": True,
}

__all__ = [
    "TWO_WAY_BOOKS_ALGO_DEFAULTS",
    "TWO_WAY_PURCHASE_ALGO_DEFAULTS",
    "TWO_WAY_RECO_CANONICAL_DEFAULTS",
    "TWO_WAY_RECO_DOCUMENT_TYPE_MATCH_DEFAULT",
    "TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT",
    "TWO_WAY_RECO_PARTYWISE_RECO_MODE_DEFAULT",
]
