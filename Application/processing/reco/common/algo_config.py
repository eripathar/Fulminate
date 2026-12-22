from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from Application.processing.reco.common.two_way_reco_settings_profile import normalize_party_name_source as normalize_books_reco_party_name_source

from Application.processing.reco.common.two_way_reco_defaults import (
    TWO_WAY_BOOKS_ALGO_DEFAULTS,
    TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT,
)

BOOKS_RECO_PARTY_NAME_SOURCE_DEFAULT = TWO_WAY_RECO_PARTY_NAME_SOURCE_DEFAULT
BOOKS_RECO_PARTY_NAME_SOURCE_KEEP_BOTH = "both"

BOOKS_RECO_ALGO_DEFAULTS: dict[str, object] = dict(TWO_WAY_BOOKS_ALGO_DEFAULTS)

BOOKS_RECO_ALGO_ALIASES: dict[str, str] = {
    "match_tolerance": "tax_amount_tol",
    "taxable_tolerance": "value_tier_small_abs_tol",
    "fuzzy_threshold": "fuzzy_inv_threshold",
    "pass1_doc_number_probable_percent": "fuzzy_inv_threshold",
    "pass1_doc_value_exact_tol": "inv_value_exact_tol",
    "pass1_doc_value_strong_tol": "inv_value_strong_tol",
    "pass1_doc_value_probable_tol": "inv_value_probable_tol",
    "pass1_taxable_exact_tol": "taxable_exact_tol",
    "pass1_taxable_strong_tol": "taxable_strong_tol",
    "pass1_taxable_probable_tol": "taxable_probable_tol",
    "pass1_tax_exact_tol": "tax_exact_tol",
    "pass1_tax_strong_tol": "tax_strong_tol",
    "pass1_tax_probable_tol": "tax_probable_tol",
    "pass1_date_exact_tol_days": "date_exact_tol_days",
    "pass1_date_strong_tol_days": "date_strong_tol_days",
    "pass1_date_probable_tol_days": "date_probable_tol_days",
    "cleanup_doc_ignore_leading_zeros": "strip_leading_zeros",
    "cleanup_doc_ignore_fy_suffix": "strip_fy_suffix",
    "cleanup_doc_short_length": "short_inv_max_len",
    "scoring_name_similarity_high_percent": "name_sim_high",
    "scoring_name_similarity_low_percent": "name_sim_low",
    "pass2_probable_use_scoring": "second_pass_use_probable",
    "pass2_mismatch_use_scoring": "second_pass_use_mismatch",
    "pass2_exact_score": "exact_score",
    "pass2_strong_score": "strong_score",
    "pass2_probable_score": "probable_score",
    "pass2_score_exact_percent": "exact_score",
    "pass2_score_strong_percent": "strong_score",
    "pass2_score_probable_percent": "probable_score",
    "pass3_enable_rerank": "enable_two_pass",
    "pass3_enable_orphan_clustering": "enable_orphan_clustering",
}

BOOKS_RECO_ALGO_BOOL_KEYS = {
    "strip_leading_zeros",
    "strip_fy_suffix",
    "enable_two_pass",
    "enable_orphan_clustering",
    "second_pass_use_probable",
    "second_pass_use_mismatch",
}

BOOKS_RECO_ALGO_INT_KEYS = {
    "date_tolerance_days",
    "date_exact_tol_days",
    "date_strong_tol_days",
    "date_probable_tol_days",
    "short_inv_max_len",
}

BOOKS_RECO_ALGO_FLOAT_KEYS = {
    "tax_amount_tol",
    "fuzzy_inv_threshold",
    "name_sim_high",
    "name_sim_low",
    "exact_score",
    "strong_score",
    "probable_score",
    "inv_value_exact_tol",
    "inv_value_strong_tol",
    "inv_value_probable_tol",
    "taxable_exact_tol",
    "taxable_strong_tol",
    "taxable_probable_tol",
    "tax_exact_tol",
    "tax_strong_tol",
    "tax_probable_tol",
    "value_tier_small_max",
    "value_tier_large_min",
    "value_tier_small_abs_tol",
    "value_tier_small_pct_tol",
    "value_tier_mid_pct_tol",
    "value_tier_large_pct_tol",
    "two_pass_min_score_delta",
}

BOOKS_RECO_SETTINGS_BY_ALGO_KEY: dict[str, str] = {
    key: f"books_reco_{key}" for key in BOOKS_RECO_ALGO_DEFAULTS
}

_LEGACY_SETTINGS_BY_ALGO_KEY: dict[str, str] = {
    "tax_amount_tol": "purchase_reco_match_tolerance",
    "value_tier_small_abs_tol": "purchase_reco_taxable_tolerance",
    "date_tolerance_days": "purchase_reco_date_tolerance_days",
    "fuzzy_inv_threshold": "purchase_reco_fuzzy_threshold",
    "strip_leading_zeros": "purchase_reco_strip_leading_zeros",
}

_LEGACY_DIRECT_SETTINGS_BY_ALGO_KEY: dict[str, str] = {
    key: f"purchase_reco_{key}" for key in BOOKS_RECO_ALGO_DEFAULTS
}


def build_books_reco_algo_config_from_settings(settings: Mapping[str, Any]) -> dict[str, object]:
    return _build_algo_config_from_settings(
        settings,
        algo_defaults=BOOKS_RECO_ALGO_DEFAULTS,
        normalize_algo_config=normalize_books_reco_algo_config,
        primary_settings_by_algo_key=BOOKS_RECO_SETTINGS_BY_ALGO_KEY,
        fallback_settings_by_algo_key=_LEGACY_DIRECT_SETTINGS_BY_ALGO_KEY,
        legacy_settings_by_algo_key=_LEGACY_SETTINGS_BY_ALGO_KEY,
    )


def store_books_reco_algo_config_in_settings(
    settings: dict[str, Any],
    algo_config: Mapping[str, Any] | None,
) -> dict[str, object]:
    return _store_algo_config_in_settings(
        settings,
        algo_config,
        normalize_algo_config=normalize_books_reco_algo_config,
        settings_by_algo_key=BOOKS_RECO_SETTINGS_BY_ALGO_KEY,
    )


def normalize_books_reco_algo_config(raw: Mapping[str, Any] | None) -> dict[str, object]:
    normalized = dict(BOOKS_RECO_ALGO_DEFAULTS)
    saw_tax_amount_tol = False
    saw_taxable_tol = False
    saw_date_tol = False
    for raw_key, raw_value in dict(raw or {}).items():
        key = BOOKS_RECO_ALGO_ALIASES.get(str(raw_key or "").strip(), str(raw_key or "").strip())
        if key not in normalized:
            continue
        if key in {"fuzzy_inv_threshold", "name_sim_high", "name_sim_low"}:
            try:
                numeric = float(raw_value)
            except Exception:
                numeric = float(normalized[key])
            if numeric > 1.0:
                raw_value = numeric / 100.0
        normalized[key] = _coerce_algo_value(key, raw_value, normalized[key])
        saw_tax_amount_tol = saw_tax_amount_tol or key == "tax_amount_tol"
        saw_taxable_tol = saw_taxable_tol or key == "value_tier_small_abs_tol"
        saw_date_tol = saw_date_tol or key == "date_tolerance_days"
    if saw_tax_amount_tol:
        normalized["tax_strong_tol"] = _coerce_algo_value("tax_strong_tol", normalized["tax_amount_tol"], normalized["tax_strong_tol"])
    if saw_taxable_tol:
        normalized["taxable_strong_tol"] = _coerce_algo_value("taxable_strong_tol", normalized["value_tier_small_abs_tol"], normalized["taxable_strong_tol"])
    if saw_date_tol:
        normalized["date_probable_tol_days"] = _coerce_algo_value("date_probable_tol_days", normalized["date_tolerance_days"], normalized["date_probable_tol_days"])
    _normalize_tier_triplet(normalized, "inv_value_exact_tol", "inv_value_strong_tol", "inv_value_probable_tol")
    _normalize_tier_triplet(normalized, "taxable_exact_tol", "taxable_strong_tol", "taxable_probable_tol")
    _normalize_tier_triplet(normalized, "tax_exact_tol", "tax_strong_tol", "tax_probable_tol")
    _normalize_tier_triplet(normalized, "date_exact_tol_days", "date_strong_tol_days", "date_probable_tol_days")
    return normalized


def _build_algo_config_from_settings(
    settings: Mapping[str, Any],
    *,
    algo_defaults: Mapping[str, object],
    normalize_algo_config,
    primary_settings_by_algo_key: Mapping[str, str],
    fallback_settings_by_algo_key: Mapping[str, str],
    legacy_settings_by_algo_key: Mapping[str, str],
) -> dict[str, object]:
    raw: dict[str, object] = {}
    for key, default in algo_defaults.items():
        raw[key] = _setting_or_default(
            settings,
            primary_key=primary_settings_by_algo_key.get(key, ""),
            fallback_key=fallback_settings_by_algo_key.get(key, ""),
            legacy_key=legacy_settings_by_algo_key.get(key, ""),
            default=default,
        )
    return normalize_algo_config(raw)


def _store_algo_config_in_settings(
    settings: dict[str, Any],
    algo_config: Mapping[str, Any] | None,
    *,
    normalize_algo_config,
    settings_by_algo_key: Mapping[str, str],
) -> dict[str, object]:
    normalized = normalize_algo_config(algo_config)
    for key, value in normalized.items():
        settings[settings_by_algo_key[key]] = value
    return normalized


def _setting_or_default(
    settings: Mapping[str, Any],
    *,
    primary_key: str,
    fallback_key: str,
    legacy_key: str,
    default: object,
) -> object:
    for key in (primary_key, fallback_key, legacy_key):
        if key and key in settings:
            return settings[key]
    return default


def _coerce_algo_value(key: str, value: Any, default: object) -> object:
    if key in BOOKS_RECO_ALGO_BOOL_KEYS:
        return bool(value)
    if key in BOOKS_RECO_ALGO_INT_KEYS:
        try:
            coerced = int(float(value))
        except Exception:
            coerced = int(default)
        return max(0, coerced)
    if key in BOOKS_RECO_ALGO_FLOAT_KEYS:
        try:
            coerced = float(value)
        except Exception:
            coerced = float(default)
        if key in {"fuzzy_inv_threshold", "name_sim_high", "name_sim_low", "value_tier_small_pct_tol", "value_tier_mid_pct_tol", "value_tier_large_pct_tol"}:
            return max(0.0, min(1.0, coerced))
        return max(0.0, coerced)
    return default


def _normalize_tier_triplet(normalized: dict[str, object], exact_key: str, strong_key: str, probable_key: str) -> None:
    exact = normalized[exact_key]
    strong = normalized[strong_key]
    probable = normalized[probable_key]
    strong = max(exact, strong)
    probable = max(strong, probable)
    normalized[strong_key] = strong
    normalized[probable_key] = probable
