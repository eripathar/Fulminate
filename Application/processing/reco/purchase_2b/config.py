from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from Application.processing.reco.common.two_way_reco_settings_profile import normalize_party_name_source as normalize_purchase_reco_party_name_source

from Application.processing.reco.common.two_way_reco_defaults import (
    TWO_WAY_PURCHASE_ALGO_DEFAULTS,
    TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT,
)
from Application.processing.reco.common.two_way_reco_settings import (
    RECO_SETTINGS_ADVANCED_OPEN_KEY,
    build_two_way_reco_effective_settings,
    canonical_to_purchase_algo_config,
    normalize_two_way_reco_settings,
    store_two_way_reco_settings,
)

PURCHASE_RECO_PARTY_NAME_SOURCE_DEFAULT = TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT
PURCHASE_RECO_SETTINGS_BY_ALGO_KEY: dict[str, str] = {
    "hide_empty_amendment_columns": "hide_empty_amendment_columns",
    "pass1_inv_no_probable_percent": "purchase_reco_pass1_inv_no_probable_percent",
    "pass1_inv_value_exact_tol": "purchase_reco_pass1_inv_value_exact_tol",
    "pass1_inv_value_strong_tol": "purchase_reco_pass1_inv_value_strong_tol",
    "pass1_inv_value_probable_tol": "purchase_reco_pass1_inv_value_probable_tol",
    "pass1_taxable_exact_tol": "purchase_reco_pass1_taxable_exact_tol",
    "pass1_taxable_strong_tol": "purchase_reco_pass1_taxable_strong_tol",
    "pass1_taxable_probable_tol": "purchase_reco_pass1_taxable_probable_tol",
    "pass1_tax_exact_tol": "purchase_reco_pass1_tax_exact_tol",
    "pass1_tax_strong_tol": "purchase_reco_pass1_tax_strong_tol",
    "pass1_tax_probable_tol": "purchase_reco_pass1_tax_probable_tol",
    "pass1_date_exact_tol_days": "purchase_reco_pass1_date_exact_tol_days",
    "pass1_date_strong_tol_days": "purchase_reco_pass1_date_strong_tol_days",
    "pass1_date_probable_tol_days": "purchase_reco_pass1_date_probable_tol_days",
    "cleanup_ignore_leading_zeros": "purchase_reco_cleanup_ignore_leading_zeros",
    "cleanup_ignore_fy_suffix": "purchase_reco_cleanup_ignore_fy_suffix",
    "cleanup_short_invoice_length": "purchase_reco_cleanup_short_invoice_length",
    "name_similarity_high_percent": "purchase_reco_name_similarity_high_percent",
    "name_similarity_low_percent": "purchase_reco_name_similarity_low_percent",
    "supplier_bucket_threshold_percent": "purchase_reco_supplier_bucket_threshold_percent",
    "pass2_use_probable_scoring": "purchase_reco_pass2_use_probable_scoring",
    "pass2_use_mismatch_scoring": "purchase_reco_pass2_use_mismatch_scoring",
    "pass2_exact_score": "purchase_reco_pass2_exact_score",
    "pass2_strong_score": "purchase_reco_pass2_strong_score",
    "pass2_probable_score": "purchase_reco_pass2_probable_score",
    "pass2_import_date_tolerance_days": "purchase_reco_pass2_import_date_tolerance_days",
    "pass3_enable_rerank": "purchase_reco_pass3_enable_rerank",
    "pass3_enable_orphan_clustering": "purchase_reco_pass3_enable_orphan_clustering",
    **{key: key for key in ("purchase_reco_preserve_original_books_import", "purchase_reco_include_source_only_sheets")},
}
PURCHASE_RECO_LEGACY_SETTINGS_BY_ALGO_KEY: dict[str, str] = {
    "pass1_tax_probable_tol": "purchase_reco_match_tolerance",
    "pass1_taxable_probable_tol": "purchase_reco_taxable_tolerance",
    "pass1_date_probable_tol_days": "purchase_reco_date_tolerance_days",
    "pass1_inv_no_probable_percent": "purchase_reco_fuzzy_threshold",
    "cleanup_ignore_leading_zeros": "purchase_reco_strip_leading_zeros",
}

PURCHASE_RECO_ALGO_DEFAULTS: dict[str, object] = dict(TWO_WAY_PURCHASE_ALGO_DEFAULTS)

PURCHASE_RECO_BOOL_KEYS = {
    "cleanup_ignore_leading_zeros",
    "cleanup_ignore_fy_suffix",
    "pass2_use_probable_scoring",
    "pass2_use_mismatch_scoring",
    "pass3_enable_rerank",
    "pass3_enable_orphan_clustering",
    "purchase_reco_preserve_original_books_import", "purchase_reco_include_source_only_sheets",
}
PURCHASE_RECO_INT_KEYS = {
    "pass1_date_exact_tol_days",
    "pass1_date_strong_tol_days",
    "pass1_date_probable_tol_days",
    "pass2_import_date_tolerance_days",
    "cleanup_short_invoice_length",
}
PURCHASE_RECO_PERCENT_KEYS = {
    "pass1_inv_no_probable_percent",
    "name_similarity_high_percent",
    "name_similarity_low_percent",
    "supplier_bucket_threshold_percent",
}
PURCHASE_RECO_NUMERIC_KEYS = {
    "pass1_inv_value_exact_tol",
    "pass1_inv_value_strong_tol",
    "pass1_inv_value_probable_tol",
    "pass1_taxable_exact_tol",
    "pass1_taxable_strong_tol",
    "pass1_taxable_probable_tol",
    "pass1_tax_exact_tol",
    "pass1_tax_strong_tol",
    "pass1_tax_probable_tol",
    "pass2_exact_score",
    "pass2_strong_score",
    "pass2_probable_score",
}
PURCHASE_RECO_ALGO_BOOL_KEYS = PURCHASE_RECO_BOOL_KEYS
PURCHASE_RECO_ALGO_INT_KEYS = PURCHASE_RECO_INT_KEYS
PURCHASE_RECO_ALGO_FLOAT_KEYS = PURCHASE_RECO_PERCENT_KEYS | PURCHASE_RECO_NUMERIC_KEYS
PURCHASE_RECO_OBSOLETE_SETTINGS_KEYS = {
    "purchase_reco_match_tolerance",
    "purchase_reco_taxable_tolerance",
    "purchase_reco_date_tolerance_days",
    "purchase_reco_fuzzy_threshold",
    "purchase_reco_strip_leading_zeros",
    "purchase_reco_strip_fy_suffix",
    "purchase_reco_cleanup_ignore_state_prefix",
    "purchase_reco_strip_state_prefix",
    "purchase_reco_pass2_exact_score_percent",
    "purchase_reco_pass2_strong_score_percent",
    "purchase_reco_pass2_probable_score_percent",
    "purchase_reco_pass2_min_score_exact_percent",
    "purchase_reco_pass2_min_score_strong_percent",
    "purchase_reco_pass2_min_score_probable_percent",
    "purchase_reco_tax_amount_tol",
    "purchase_reco_fuzzy_inv_threshold",
    "purchase_reco_name_sim_high",
    "purchase_reco_name_sim_low",
    "purchase_reco_confirm_threshold",
    "purchase_reco_probable_threshold",
    "purchase_reco_suggest_threshold",
    "purchase_reco_value_tier_small_max",
    "purchase_reco_value_tier_large_min",
    "purchase_reco_value_tier_small_abs_tol",
    "purchase_reco_value_tier_small_pct_tol",
    "purchase_reco_value_tier_mid_pct_tol",
    "purchase_reco_value_tier_large_pct_tol",
    "purchase_reco_short_inv_max_len",
    "purchase_reco_enable_two_pass",
    "purchase_reco_two_pass_min_score_delta",
    "purchase_reco_enable_orphan_clustering",
}


def build_purchase_reco_algo_config_from_settings(settings: Mapping[str, Any]) -> dict[str, object]:
    settings_map = dict(settings)
    if "reco_settings_profiles" in settings_map:
        try:
            return canonical_to_purchase_algo_config(build_two_way_reco_effective_settings(settings_map, "purchase_vs_2b"))
        except Exception:
            pass
    return canonical_to_purchase_algo_config(normalize_two_way_reco_settings(_raw_purchase_canonical_settings(settings_map)))


def store_purchase_reco_algo_config_in_settings(
    settings: dict[str, Any],
    algo_config: Mapping[str, Any] | None,
) -> dict[str, object]:
    normalized = normalize_purchase_reco_algo_config(algo_config)
    advanced_open = bool(settings.get(RECO_SETTINGS_ADVANCED_OPEN_KEY, settings.get("purchase_reco_advanced_open", False)))
    canonical = normalize_two_way_reco_settings(_canonical_from_purchase_algo_config(normalized))
    store_two_way_reco_settings(settings, "purchase_vs_2b", canonical, advanced_open=advanced_open)
    for key in list(settings):
        if key in PURCHASE_RECO_OBSOLETE_SETTINGS_KEYS or key in PURCHASE_RECO_SETTINGS_BY_ALGO_KEY.values():
            settings.pop(key, None)
    for key, value in normalized.items():
        settings[PURCHASE_RECO_SETTINGS_BY_ALGO_KEY[key]] = value
    return normalized


def normalize_purchase_reco_algo_config(raw: Mapping[str, Any] | None) -> dict[str, object]:
    canonical = _raw_purchase_canonical_settings(dict(raw or {}))
    if "unmatched_sheets_mode" not in canonical and "purchase_reco_include_source_only_sheets" in canonical:
        canonical["unmatched_sheets_mode"] = "separate" if canonical["purchase_reco_include_source_only_sheets"] else "none"
    return canonical_to_purchase_algo_config(normalize_two_way_reco_settings(canonical))


def build_purchase_reco_engine_config(algo_config: Mapping[str, Any] | None) -> dict[str, object]:
    normalized = normalize_purchase_reco_algo_config(algo_config)
    return {
        "strip_leading_zeros": bool(normalized["cleanup_ignore_leading_zeros"]),
        "strip_fy_suffix": bool(normalized["cleanup_ignore_fy_suffix"]),
        "short_inv_max_len": int(normalized["cleanup_short_invoice_length"]),
        "name_sim_high": _percent_to_ratio(normalized["name_similarity_high_percent"]),
        "name_sim_low": _percent_to_ratio(normalized["name_similarity_low_percent"]),
        "supplier_bucket_threshold": _percent_to_ratio(normalized["supplier_bucket_threshold_percent"]),
        "fuzzy_inv_threshold": _percent_to_ratio(normalized["pass1_inv_no_probable_percent"]),
        "inv_value_exact_tol": float(normalized["pass1_inv_value_exact_tol"]),
        "inv_value_strong_tol": float(normalized["pass1_inv_value_strong_tol"]),
        "inv_value_probable_tol": float(normalized["pass1_inv_value_probable_tol"]),
        "taxable_exact_tol": float(normalized["pass1_taxable_exact_tol"]),
        "taxable_strong_tol": float(normalized["pass1_taxable_strong_tol"]),
        "taxable_probable_tol": float(normalized["pass1_taxable_probable_tol"]),
        "tax_exact_tol": float(normalized["pass1_tax_exact_tol"]),
        "tax_strong_tol": float(normalized["pass1_tax_strong_tol"]),
        "tax_probable_tol": float(normalized["pass1_tax_probable_tol"]),
        "date_exact_tol_days": int(normalized["pass1_date_exact_tol_days"]),
        "date_strong_tol_days": int(normalized["pass1_date_strong_tol_days"]),
        "date_probable_tol_days": int(normalized["pass1_date_probable_tol_days"]),
        "tax_amount_tol": float(normalized["pass1_tax_probable_tol"]),
        "date_tolerance_days": int(normalized["pass1_date_probable_tol_days"]),
        "exact_score": float(normalized["pass2_exact_score"]),
        "strong_score": float(normalized["pass2_strong_score"]),
        "probable_score": float(normalized["pass2_probable_score"]),
        "import_date_tolerance_days": int(normalized["pass2_import_date_tolerance_days"]),
        "second_pass_use_probable": bool(normalized["pass2_use_probable_scoring"]),
        "second_pass_use_mismatch": bool(normalized["pass2_use_mismatch_scoring"]),
        "enable_two_pass": bool(normalized["pass3_enable_rerank"]),
        "enable_orphan_clustering": bool(normalized["pass3_enable_orphan_clustering"]),
        "two_pass_min_score_delta": 0.0,
    }


def _raw_purchase_canonical_settings(raw: Mapping[str, Any]) -> dict[str, object]:
    canonical: dict[str, object] = {}
    for raw_key, raw_value in raw.items():
        source_key = str(raw_key or "").strip()
        key = _legacy_algo_key_to_new_key(source_key) or source_key
        canonical_key = _purchase_algo_key_to_canonical(key)
        if canonical_key:
            canonical[canonical_key] = _normalize_legacy_purchase_value(source_key, canonical_key, raw_value)
    return canonical


def _canonical_from_purchase_algo_config(raw: Mapping[str, Any]) -> dict[str, object]:
    canonical: dict[str, object] = {}
    for raw_key, raw_value in dict(raw or {}).items():
        source_key = str(raw_key or "").strip()
        canonical_key = _purchase_algo_key_to_canonical(_legacy_algo_key_to_new_key(source_key) or source_key)
        if canonical_key:
            canonical[canonical_key] = _normalize_legacy_purchase_value(source_key, canonical_key, raw_value)
    return canonical


def _purchase_algo_key_to_canonical(key: str) -> str:
    return {
        "pass1_inv_no_probable_percent": "pass1_doc_number_probable_percent",
        "pass1_inv_value_exact_tol": "pass1_doc_value_exact_tol",
        "pass1_inv_value_strong_tol": "pass1_doc_value_strong_tol",
        "pass1_inv_value_probable_tol": "pass1_doc_value_probable_tol",
        "pass1_taxable_exact_tol": "pass1_taxable_exact_tol",
        "pass1_taxable_strong_tol": "pass1_taxable_strong_tol",
        "pass1_taxable_probable_tol": "pass1_taxable_probable_tol",
        "pass1_tax_exact_tol": "pass1_tax_exact_tol",
        "pass1_tax_strong_tol": "pass1_tax_strong_tol",
        "pass1_tax_probable_tol": "pass1_tax_probable_tol",
        "pass1_date_exact_tol_days": "pass1_date_exact_tol_days",
        "pass1_date_strong_tol_days": "pass1_date_strong_tol_days",
        "pass1_date_probable_tol_days": "pass1_date_probable_tol_days",
        "cleanup_ignore_leading_zeros": "cleanup_doc_ignore_leading_zeros",
        "cleanup_ignore_fy_suffix": "cleanup_doc_ignore_fy_suffix",
        "cleanup_short_invoice_length": "cleanup_doc_short_length",
        "name_similarity_high_percent": "scoring_name_similarity_high_percent",
        "name_similarity_low_percent": "scoring_name_similarity_low_percent",
        "supplier_bucket_threshold_percent": "supplier_bucket_threshold_percent",
        "pass2_use_probable_scoring": "pass2_probable_use_scoring",
        "pass2_use_mismatch_scoring": "pass2_mismatch_use_scoring",
        "pass2_exact_score": "pass2_exact_score",
        "pass2_strong_score": "pass2_strong_score",
        "pass2_probable_score": "pass2_probable_score",
        "pass2_import_date_tolerance_days": "pass2_import_date_tolerance_days",
        "pass3_enable_rerank": "pass3_enable_rerank",
        "pass3_enable_orphan_clustering": "pass3_enable_orphan_clustering",
        **{key: key for key in ("purchase_reco_preserve_original_books_import", "purchase_reco_include_source_only_sheets")},
    }.get(key, key if key in {
        "pass1_doc_number_probable_percent",
        "pass1_doc_value_exact_tol",
        "pass1_doc_value_strong_tol",
        "pass1_doc_value_probable_tol",
        "pass1_taxable_exact_tol",
        "pass1_taxable_strong_tol",
        "pass1_taxable_probable_tol",
        "pass1_tax_exact_tol",
        "pass1_tax_strong_tol",
        "pass1_tax_probable_tol",
        "pass1_date_exact_tol_days",
        "pass1_date_strong_tol_days",
        "pass1_date_probable_tol_days",
        "cleanup_doc_ignore_leading_zeros",
        "cleanup_doc_ignore_fy_suffix",
        "cleanup_doc_short_length",
        "scoring_name_similarity_high_percent",
        "scoring_name_similarity_low_percent",
        "supplier_bucket_threshold_percent",
        "pass2_probable_use_scoring",
        "pass2_mismatch_use_scoring",
        "pass2_exact_score",
        "pass2_strong_score",
        "pass2_probable_score",
        "pass2_import_date_tolerance_days",
        "pass3_enable_rerank",
        "pass3_enable_orphan_clustering",
        "purchase_reco_preserve_original_books_import",
        "unmatched_sheets_mode",
        "hide_empty_amendment_columns",
    } else "")


def _percent_to_ratio(value: object) -> float:
    try:
        numeric = float(value)
    except Exception:
        numeric = 0.0
    return max(0.0, min(1.0, numeric / 100.0))


def _normalize_legacy_purchase_value(source_key: str, canonical_key: str, value: Any) -> Any:
    if canonical_key not in {"pass1_doc_number_probable_percent", "scoring_name_similarity_high_percent", "scoring_name_similarity_low_percent"}:
        return value
    if source_key in {
        "purchase_reco_name_sim_high",
        "purchase_reco_name_sim_low",
        "books_reco_name_sim_high",
        "books_reco_name_sim_low",
        "purchase_reco_fuzzy_threshold",
        "books_reco_fuzzy_inv_threshold",
        "fuzzy_inv_threshold",
        "name_sim_high",
        "name_sim_low",
    }:
        try:
            numeric = float(value)
        except Exception:
            return value
        if 0.0 <= numeric <= 1.0:
            return numeric * 100.0
    return value


def _legacy_algo_key_to_new_key(raw_key: str) -> str:
    mapping = {
        "pass1_doc_number_probable_percent": "pass1_inv_no_probable_percent",
        "pass1_doc_value_exact_tol": "pass1_inv_value_exact_tol",
        "pass1_doc_value_strong_tol": "pass1_inv_value_strong_tol",
        "pass1_doc_value_probable_tol": "pass1_inv_value_probable_tol",
        "pass1_taxable_exact_tol": "pass1_taxable_exact_tol",
        "pass1_taxable_strong_tol": "pass1_taxable_strong_tol",
        "pass1_taxable_probable_tol": "pass1_taxable_probable_tol",
        "pass1_tax_exact_tol": "pass1_tax_exact_tol",
        "pass1_tax_strong_tol": "pass1_tax_strong_tol",
        "pass1_tax_probable_tol": "pass1_tax_probable_tol",
        "pass1_date_exact_tol_days": "pass1_date_exact_tol_days",
        "pass1_date_strong_tol_days": "pass1_date_strong_tol_days",
        "pass1_date_probable_tol_days": "pass1_date_probable_tol_days",
        "cleanup_doc_ignore_leading_zeros": "cleanup_ignore_leading_zeros",
        "cleanup_doc_ignore_fy_suffix": "cleanup_ignore_fy_suffix",
        "cleanup_doc_short_length": "cleanup_short_invoice_length",
        "scoring_name_similarity_high_percent": "name_similarity_high_percent",
        "scoring_name_similarity_low_percent": "name_similarity_low_percent",
        "pass2_probable_use_scoring": "pass2_use_probable_scoring",
        "pass2_mismatch_use_scoring": "pass2_use_mismatch_scoring",
        "pass2_exact_score": "pass2_exact_score",
        "pass2_strong_score": "pass2_strong_score",
        "pass2_probable_score": "pass2_probable_score",
        "pass2_score_exact_percent": "pass2_exact_score",
        "pass2_score_strong_percent": "pass2_strong_score",
        "pass2_score_probable_percent": "pass2_probable_score",
        "pass3_enable_rerank": "pass3_enable_rerank",
        "pass3_enable_orphan_clustering": "pass3_enable_orphan_clustering",
        "fuzzy_inv_threshold": "pass1_inv_no_probable_percent",
        "pass1_inv_no_probable_percent": "pass1_inv_no_probable_percent",
        "inv_value_exact_tol": "pass1_inv_value_exact_tol",
        "inv_value_strong_tol": "pass1_inv_value_strong_tol",
        "inv_value_probable_tol": "pass1_inv_value_probable_tol",
        "taxable_exact_tol": "pass1_taxable_exact_tol",
        "taxable_strong_tol": "pass1_taxable_strong_tol",
        "taxable_probable_tol": "pass1_taxable_probable_tol",
        "tax_exact_tol": "pass1_tax_exact_tol",
        "tax_strong_tol": "pass1_tax_strong_tol",
        "tax_probable_tol": "pass1_tax_probable_tol",
        "date_exact_tol_days": "pass1_date_exact_tol_days",
        "date_strong_tol_days": "pass1_date_strong_tol_days",
        "date_probable_tol_days": "pass1_date_probable_tol_days",
        "strip_leading_zeros": "cleanup_ignore_leading_zeros",
        "strip_fy_suffix": "cleanup_ignore_fy_suffix",
        "short_inv_max_len": "cleanup_short_invoice_length",
        "name_sim_high": "name_similarity_high_percent",
        "name_sim_low": "name_similarity_low_percent",
        "second_pass_use_probable": "pass2_use_probable_scoring",
        "second_pass_use_mismatch": "pass2_use_mismatch_scoring",
        "enable_two_pass": "pass3_enable_rerank",
        "enable_orphan_clustering": "pass3_enable_orphan_clustering",
        "purchase_reco_match_tolerance": "pass1_tax_probable_tol",
        "purchase_reco_taxable_tolerance": "pass1_taxable_probable_tol",
        "purchase_reco_date_tolerance_days": "pass1_date_probable_tol_days",
        "purchase_reco_fuzzy_threshold": "pass1_inv_no_probable_percent",
        "purchase_reco_strip_leading_zeros": "cleanup_ignore_leading_zeros",
        "purchase_reco_strip_fy_suffix": "cleanup_ignore_fy_suffix",
        "purchase_reco_short_inv_max_len": "cleanup_short_invoice_length",
        "purchase_reco_name_sim_high": "name_similarity_high_percent",
        "purchase_reco_name_sim_low": "name_similarity_low_percent",
        "purchase_reco_enable_two_pass": "pass3_enable_rerank",
        "purchase_reco_enable_orphan_clustering": "pass3_enable_orphan_clustering",
        "purchase_reco_fuzzy_inv_threshold": "pass1_inv_no_probable_percent",
        "purchase_reco_tax_amount_tol": "pass1_tax_probable_tol",
        "purchase_reco_pass2_exact_score": "pass2_exact_score",
        "purchase_reco_pass2_strong_score": "pass2_strong_score",
        "purchase_reco_pass2_probable_score": "pass2_probable_score",
        "purchase_reco_pass2_exact_score_percent": "pass2_exact_score",
        "purchase_reco_pass2_strong_score_percent": "pass2_strong_score",
        "purchase_reco_pass2_probable_score_percent": "pass2_probable_score",
        "purchase_reco_pass2_min_score_exact_percent": "pass2_exact_score",
        "purchase_reco_pass2_min_score_strong_percent": "pass2_strong_score",
        "purchase_reco_pass2_min_score_probable_percent": "pass2_probable_score",
    }
    return mapping.get(raw_key, "")


__all__ = [
    "PURCHASE_RECO_ALGO_BOOL_KEYS",
    "PURCHASE_RECO_ALGO_DEFAULTS",
    "PURCHASE_RECO_ALGO_FLOAT_KEYS",
    "PURCHASE_RECO_ALGO_INT_KEYS",
    "PURCHASE_RECO_BOOL_KEYS",
    "PURCHASE_RECO_INT_KEYS",
    "PURCHASE_RECO_LEGACY_SETTINGS_BY_ALGO_KEY",
    "PURCHASE_RECO_NUMERIC_KEYS",
    "PURCHASE_RECO_OBSOLETE_SETTINGS_KEYS",
    "PURCHASE_RECO_PARTY_NAME_SOURCE_DEFAULT",
    "PURCHASE_RECO_PERCENT_KEYS",
    "PURCHASE_RECO_SETTINGS_BY_ALGO_KEY",
    "build_purchase_reco_algo_config_from_settings",
    "build_purchase_reco_engine_config",
    "normalize_purchase_reco_algo_config",
    "normalize_purchase_reco_party_name_source",
    "store_purchase_reco_algo_config_in_settings",
]
