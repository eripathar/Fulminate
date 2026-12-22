from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from math import isfinite
from typing import Any

from .two_way_reco_defaults import RECO_EXCEL_OPTIONS, normalize_reco_excel_option
from .two_way_reco_settings_profile import (
    RECO_SETTINGS_ADVANCED_OPEN_KEY,
    RECO_SETTINGS_SCHEMA_VERSION,
    RECO_SETTINGS_STORAGE_KEY,
    SUPPORTED_TWO_WAY_RECO_KINDS,
    TWO_WAY_RECO_DEFAULTS,
    TWO_WAY_RECO_PROFILE_ID,
    build_two_way_reco_settings_payload,
    normalize_document_type_match_mode,
    normalize_party_name_source,
    normalize_partywise_reco_mode,
    normalize_two_way_reco_kind,
    normalize_variance_color_mode,
)

_CANONICAL_BOOL_KEYS = {"cleanup_doc_ignore_leading_zeros", "cleanup_doc_ignore_fy_suffix", "pass2_probable_use_scoring", "pass2_mismatch_use_scoring", "pass3_enable_rerank", "pass3_enable_orphan_clustering", "purchase_reco_exclude_rcm", "purchase_reco_exclude_ineligible", "purchase_reco_preserve_original_books_import", "purchase_reco_include_source_only_sheets", "eight_a_reco_include_source_only_sheets", "sales_reco_include_source_only_sheets"}
_CANONICAL_BOOL_KEYS.update({"show_match_step", "show_algo_score", "show_suggested_3b", "hide_empty_amendment_columns"})
_CANONICAL_INT_KEYS = {"pass1_date_exact_tol_days", "pass1_date_strong_tol_days", "pass1_date_probable_tol_days", "pass2_import_date_tolerance_days", "cleanup_doc_short_length"}
_CANONICAL_FLOAT_KEYS = set(TWO_WAY_RECO_DEFAULTS) - _CANONICAL_BOOL_KEYS - _CANONICAL_INT_KEYS - {"export_party_name_source", "document_type_match_mode", "partywise_reco_mode", "variance_color_mode", "purchase_sysgen_validation_source", "unmatched_sheets_mode"} - RECO_EXCEL_OPTIONS.keys()
_SHARED_SETTINGS = {"variance_color_mode", *RECO_EXCEL_OPTIONS}
_PERCENT_KEYS = {"pass1_doc_number_probable_percent", "scoring_name_similarity_high_percent", "scoring_name_similarity_low_percent", "supplier_bucket_threshold_percent"}

_LEGACY_KEY_MAP: dict[str, str] = {
    "purchase_reco_pass1_inv_no_probable_percent": "pass1_doc_number_probable_percent",
    "purchase_reco_pass1_inv_value_exact_tol": "pass1_doc_value_exact_tol",
    "purchase_reco_pass1_inv_value_strong_tol": "pass1_doc_value_strong_tol",
    "purchase_reco_pass1_inv_value_probable_tol": "pass1_doc_value_probable_tol",
    "purchase_reco_pass1_taxable_exact_tol": "pass1_taxable_exact_tol",
    "purchase_reco_pass1_taxable_strong_tol": "pass1_taxable_strong_tol",
    "purchase_reco_pass1_taxable_probable_tol": "pass1_taxable_probable_tol",
    "purchase_reco_pass1_tax_exact_tol": "pass1_tax_exact_tol",
    "purchase_reco_pass1_tax_strong_tol": "pass1_tax_strong_tol",
    "purchase_reco_pass1_tax_probable_tol": "pass1_tax_probable_tol",
    "purchase_reco_pass1_date_exact_tol_days": "pass1_date_exact_tol_days",
    "purchase_reco_pass1_date_strong_tol_days": "pass1_date_strong_tol_days",
    "purchase_reco_pass1_date_probable_tol_days": "pass1_date_probable_tol_days",
    "purchase_reco_cleanup_ignore_leading_zeros": "cleanup_doc_ignore_leading_zeros",
    "purchase_reco_cleanup_ignore_fy_suffix": "cleanup_doc_ignore_fy_suffix",
    "purchase_reco_cleanup_short_invoice_length": "cleanup_doc_short_length",
    "purchase_reco_name_similarity_high_percent": "scoring_name_similarity_high_percent",
    "purchase_reco_name_similarity_low_percent": "scoring_name_similarity_low_percent",
    "purchase_reco_supplier_bucket_threshold_percent": "supplier_bucket_threshold_percent",
    "purchase_reco_pass2_use_probable_scoring": "pass2_probable_use_scoring",
    "purchase_reco_pass2_use_mismatch_scoring": "pass2_mismatch_use_scoring",
    "purchase_reco_pass2_exact_score": "pass2_exact_score",
    "purchase_reco_pass2_strong_score": "pass2_strong_score",
    "purchase_reco_pass2_probable_score": "pass2_probable_score",
    "purchase_reco_pass2_exact_score_percent": "pass2_exact_score",
    "purchase_reco_pass2_strong_score_percent": "pass2_strong_score",
    "purchase_reco_pass2_probable_score_percent": "pass2_probable_score",
    "purchase_reco_pass2_min_score_exact_percent": "pass2_exact_score",
    "purchase_reco_pass2_min_score_strong_percent": "pass2_strong_score",
    "purchase_reco_pass2_min_score_probable_percent": "pass2_probable_score",
    "purchase_reco_pass3_enable_rerank": "pass3_enable_rerank",
    "purchase_reco_pass3_enable_orphan_clustering": "pass3_enable_orphan_clustering",
    "purchase_reco_match_tolerance": "pass1_tax_probable_tol",
    "purchase_reco_taxable_tolerance": "pass1_taxable_probable_tol",
    "purchase_reco_date_tolerance_days": "pass1_date_probable_tol_days",
    "purchase_reco_fuzzy_threshold": "pass1_doc_number_probable_percent",
    "purchase_reco_strip_leading_zeros": "cleanup_doc_ignore_leading_zeros",
    "purchase_reco_strip_fy_suffix": "cleanup_doc_ignore_fy_suffix",
    "purchase_reco_name_sim_high": "scoring_name_similarity_high_percent",
    "purchase_reco_name_sim_low": "scoring_name_similarity_low_percent",
    "purchase_reco_short_inv_max_len": "cleanup_doc_short_length",
    "purchase_reco_enable_two_pass": "pass3_enable_rerank",
    "purchase_reco_enable_orphan_clustering": "pass3_enable_orphan_clustering",
    "books_reco_tax_amount_tol": "pass1_tax_probable_tol",
    "books_reco_fuzzy_inv_threshold": "pass1_doc_number_probable_percent",
    "books_reco_strip_leading_zeros": "cleanup_doc_ignore_leading_zeros",
    "books_reco_strip_fy_suffix": "cleanup_doc_ignore_fy_suffix",
    "books_reco_name_sim_high": "scoring_name_similarity_high_percent",
    "books_reco_name_sim_low": "scoring_name_similarity_low_percent",
    "books_reco_exact_score": "pass2_exact_score",
    "books_reco_strong_score": "pass2_strong_score",
    "books_reco_probable_score": "pass2_probable_score",
    "books_reco_inv_value_exact_tol": "pass1_doc_value_exact_tol",
    "books_reco_inv_value_strong_tol": "pass1_doc_value_strong_tol",
    "books_reco_inv_value_probable_tol": "pass1_doc_value_probable_tol",
    "books_reco_taxable_exact_tol": "pass1_taxable_exact_tol",
    "books_reco_taxable_strong_tol": "pass1_taxable_strong_tol",
    "books_reco_taxable_probable_tol": "pass1_taxable_probable_tol",
    "books_reco_tax_exact_tol": "pass1_tax_exact_tol",
    "books_reco_tax_strong_tol": "pass1_tax_strong_tol",
    "books_reco_tax_probable_tol": "pass1_tax_probable_tol",
    "books_reco_date_exact_tol_days": "pass1_date_exact_tol_days",
    "books_reco_date_strong_tol_days": "pass1_date_strong_tol_days",
    "books_reco_date_probable_tol_days": "pass1_date_probable_tol_days",
    "books_reco_second_pass_use_probable": "pass2_probable_use_scoring",
    "books_reco_second_pass_use_mismatch": "pass2_mismatch_use_scoring",
    "books_reco_short_inv_max_len": "cleanup_doc_short_length",
    "books_reco_enable_two_pass": "pass3_enable_rerank",
    "books_reco_enable_orphan_clustering": "pass3_enable_orphan_clustering",
}
_LEGACY_PARTY_NAME_KEYS = ("purchase_reco_party_name_source", "books_reco_party_name_source")
_LEGACY_ADVANCED_OPEN_KEYS = (RECO_SETTINGS_ADVANCED_OPEN_KEY, "purchase_reco_advanced_open", "books_reco_advanced_open")
_LEGACY_REMOVE_KEYS = set(_LEGACY_KEY_MAP) | set(_LEGACY_PARTY_NAME_KEYS) | set(_LEGACY_ADVANCED_OPEN_KEYS)
_LEGACY_REMOVE_ALIASES = _LEGACY_REMOVE_KEYS | {key.replace("_", " ") for key in _LEGACY_REMOVE_KEYS}


def normalize_two_way_reco_settings(raw: Mapping[str, Any] | None) -> dict[str, object]:
    normalized = dict(TWO_WAY_RECO_DEFAULTS)
    for raw_key, raw_value in dict(raw or {}).items():
        key = str(raw_key or "").strip()
        if key not in normalized:
            continue
        normalized[key] = _coerce_value(key, raw_value, normalized[key])
    _normalize_tier_triplet(normalized, "pass1_doc_value_exact_tol", "pass1_doc_value_strong_tol", "pass1_doc_value_probable_tol")
    _normalize_tier_triplet(normalized, "pass1_taxable_exact_tol", "pass1_taxable_strong_tol", "pass1_taxable_probable_tol")
    _normalize_tier_triplet(normalized, "pass1_tax_exact_tol", "pass1_tax_strong_tol", "pass1_tax_probable_tol")
    _normalize_tier_triplet(normalized, "pass1_date_exact_tol_days", "pass1_date_strong_tol_days", "pass1_date_probable_tol_days")
    _normalize_score_triplet(normalized)
    normalized["export_party_name_source"] = normalize_party_name_source(normalized.get("export_party_name_source"))
    normalized["document_type_match_mode"] = normalize_document_type_match_mode(normalized.get("document_type_match_mode"))
    normalized["partywise_reco_mode"] = normalize_partywise_reco_mode(normalized.get("partywise_reco_mode"))
    normalized["variance_color_mode"] = normalize_variance_color_mode(normalized.get("variance_color_mode"))
    normalized["purchase_sysgen_validation_source"] = normalize_purchase_sysgen_validation_source(normalized.get("purchase_sysgen_validation_source"))
    return normalized


def migrate_two_way_reco_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    values = dict(settings)
    profiles = dict(values.get(RECO_SETTINGS_STORAGE_KEY, {}))
    current = dict(profiles.get(TWO_WAY_RECO_PROFILE_ID, {}))
    raw_base = current.get("base_settings") if current else _extract_legacy_canonical_settings(values)
    base_settings = normalize_two_way_reco_settings(raw_base)
    if "export_party_name_source" not in (raw_base or {}):
        base_settings.pop("export_party_name_source", None)
    kind_overrides = {normalize_two_way_reco_kind(kind): {key: value for key, value in normalize_two_way_reco_settings(override).items() if key in dict(override)} for kind, override in dict(current.get("kind_overrides", {})).items() if str(kind or "").strip()}
    for kind in SUPPORTED_TWO_WAY_RECO_KINDS:
        kind_overrides.setdefault(kind, {})
    advanced_open = _resolve_legacy_advanced_open(values, current.get("advanced_open", False))
    profiles[TWO_WAY_RECO_PROFILE_ID] = {"schema_version": RECO_SETTINGS_SCHEMA_VERSION, "base_settings": base_settings, "kind_overrides": kind_overrides, "advanced_open": bool(advanced_open)}
    values[RECO_SETTINGS_STORAGE_KEY] = profiles
    values[RECO_SETTINGS_ADVANCED_OPEN_KEY] = bool(advanced_open)
    for key in _LEGACY_REMOVE_ALIASES:
        values.pop(key, None)
    return values


def build_two_way_reco_effective_settings(settings: Mapping[str, Any], reco_kind: str) -> dict[str, object]:
    normalized_kind = normalize_two_way_reco_kind(reco_kind)
    profile = _get_profile(settings)
    effective = normalize_two_way_reco_settings(profile.get("base_settings"))
    raw_override = dict(profile.get("kind_overrides", {})).get(normalized_kind, {})
    normalized_override = normalize_two_way_reco_settings(raw_override)
    effective.update({
        key: normalized_override[key]
        for key in dict(raw_override)
        if key in normalized_override and key not in _SHARED_SETTINGS
    })
    legacy_key = {"purchase_vs_2b": "purchase_reco_include_source_only_sheets", "gstr8a_vs_2b": "eight_a_reco_include_source_only_sheets"}.get(normalized_kind)
    if legacy_key and "unmatched_sheets_mode" not in raw_override:
        effective["unmatched_sheets_mode"] = "separate" if effective[legacy_key] else "none"
    return effective


def resolve_purchase_reco_overrides(overrides: Mapping[str, object]) -> dict[str, object]:
    """Resolve explicit file overrides using the same defaults and constraints as the app."""
    base = build_two_way_reco_effective_settings({}, "purchase_vs_2b")
    for key in ("eight_a_reco_include_source_only_sheets", "sales_reco_include_source_only_sheets",
                "purchase_reco_include_source_only_sheets"):
        base.pop(key)
    for key, value in overrides.items():
        if key not in base:
            raise ValueError(f"Unsupported Purchase-vs-2B setting {key!r}.")
        if key == "purchase_sysgen_validation_source" and value != base[key]:
            raise ValueError(f"{key} must be 'none' in the standalone CLI. Use the app for SysGen validation.")
        if key in _CANONICAL_BOOL_KEYS and type(value) is not bool:
            raise ValueError(f"{key} must be true or false.")
        if key in _CANONICAL_FLOAT_KEYS or key in _CANONICAL_INT_KEYS:
            try:
                finite_number = type(value) in (int, float) and isfinite(value)
            except OverflowError:
                finite_number = False
            if not finite_number:
                raise ValueError(f"{key} must be a finite number.")
            if key in _CANONICAL_INT_KEYS and value != int(value):
                raise ValueError(f"{key} must be a whole number.")
    merged = {**base, **overrides}
    normalized = normalize_two_way_reco_settings(merged)
    for key, value in merged.items():
        if value != normalized[key]:
            raise ValueError(f"{key} has an unsupported value or conflicts with the effective tier ordering.")
    return {key: normalized[key] for key in merged}


def get_two_way_reco_setup_payload(settings: Mapping[str, Any], reco_kind: str) -> dict[str, Any]:
    migrated = migrate_two_way_reco_settings(settings)
    effective = build_two_way_reco_effective_settings(migrated, reco_kind)
    profile = _get_profile(migrated)
    return build_two_way_reco_settings_payload(migrated, reco_kind, effective, advanced_open=bool(profile.get("advanced_open", False)))


def store_two_way_reco_settings(settings: dict[str, Any], reco_kind: str, effective_settings: Mapping[str, Any] | None, *, advanced_open: bool = False) -> dict[str, object]:
    normalized_kind = normalize_two_way_reco_kind(reco_kind)
    migrated = migrate_two_way_reco_settings(settings)
    supplied = dict(effective_settings or {})
    current = build_two_way_reco_effective_settings(migrated, normalized_kind)
    for key in ("export_party_name_source", *RECO_EXCEL_OPTIONS):
        supplied.setdefault(key, current[key])
    normalized_effective = normalize_two_way_reco_settings(supplied)
    profiles = dict(migrated.get(RECO_SETTINGS_STORAGE_KEY, {}))
    profile = dict(profiles.get(TWO_WAY_RECO_PROFILE_ID, {}))
    base_settings = dict(profile.get("base_settings", {}))
    base_settings.update({key: normalized_effective[key] for key in _SHARED_SETTINGS if key in supplied})
    kind_overrides = dict(profile.get("kind_overrides", {}))
    kind_overrides[normalized_kind] = _dict_diff(normalize_two_way_reco_settings(base_settings), normalized_effective) | ({"purchase_sysgen_validation_source": normalized_effective["purchase_sysgen_validation_source"]} if "purchase_sysgen_validation_source" in dict(effective_settings or {}) else {})
    if normalized_kind in {"purchase_vs_2b", "gstr8a_vs_2b"}:
        kind_overrides[normalized_kind]["unmatched_sheets_mode"] = normalized_effective["unmatched_sheets_mode"]
    profiles[TWO_WAY_RECO_PROFILE_ID] = {"schema_version": RECO_SETTINGS_SCHEMA_VERSION, "base_settings": base_settings, "kind_overrides": kind_overrides, "advanced_open": bool(advanced_open)}
    migrated[RECO_SETTINGS_STORAGE_KEY] = profiles
    migrated[RECO_SETTINGS_ADVANCED_OPEN_KEY] = bool(advanced_open)
    for key in _LEGACY_REMOVE_ALIASES:
        migrated.pop(key, None)
    settings.clear()
    settings.update(migrated)
    return normalized_effective


def canonical_to_purchase_algo_config(canonical_settings: Mapping[str, Any] | None) -> dict[str, object]:
    normalized = normalize_two_way_reco_settings(canonical_settings)
    return {
        "pass1_inv_no_probable_percent": normalized["pass1_doc_number_probable_percent"],
        "pass1_inv_value_exact_tol": normalized["pass1_doc_value_exact_tol"],
        "pass1_inv_value_strong_tol": normalized["pass1_doc_value_strong_tol"],
        "pass1_inv_value_probable_tol": normalized["pass1_doc_value_probable_tol"],
        "pass1_taxable_exact_tol": normalized["pass1_taxable_exact_tol"],
        "pass1_taxable_strong_tol": normalized["pass1_taxable_strong_tol"],
        "pass1_taxable_probable_tol": normalized["pass1_taxable_probable_tol"],
        "pass1_tax_exact_tol": normalized["pass1_tax_exact_tol"],
        "pass1_tax_strong_tol": normalized["pass1_tax_strong_tol"],
        "pass1_tax_probable_tol": normalized["pass1_tax_probable_tol"],
        "pass1_date_exact_tol_days": normalized["pass1_date_exact_tol_days"],
        "pass1_date_strong_tol_days": normalized["pass1_date_strong_tol_days"],
        "pass1_date_probable_tol_days": normalized["pass1_date_probable_tol_days"],
        "cleanup_ignore_leading_zeros": normalized["cleanup_doc_ignore_leading_zeros"],
        "cleanup_ignore_fy_suffix": normalized["cleanup_doc_ignore_fy_suffix"],
        "cleanup_short_invoice_length": normalized["cleanup_doc_short_length"],
        "name_similarity_high_percent": normalized["scoring_name_similarity_high_percent"],
        "name_similarity_low_percent": normalized["scoring_name_similarity_low_percent"],
        "supplier_bucket_threshold_percent": normalized["supplier_bucket_threshold_percent"],
        "pass2_use_probable_scoring": normalized["pass2_probable_use_scoring"],
        "pass2_use_mismatch_scoring": normalized["pass2_mismatch_use_scoring"],
        "pass2_exact_score": normalized["pass2_exact_score"],
        "pass2_strong_score": normalized["pass2_strong_score"],
        "pass2_probable_score": normalized["pass2_probable_score"],
        "pass2_import_date_tolerance_days": normalized["pass2_import_date_tolerance_days"],
        "pass3_enable_rerank": normalized["pass3_enable_rerank"],
        "pass3_enable_orphan_clustering": normalized["pass3_enable_orphan_clustering"],
        "purchase_sysgen_validation_source": normalized["purchase_sysgen_validation_source"],
        "purchase_reco_preserve_original_books_import": normalized["purchase_reco_preserve_original_books_import"],
        "purchase_reco_include_source_only_sheets": normalized["purchase_reco_include_source_only_sheets"],
        "unmatched_sheets_mode": normalized["unmatched_sheets_mode"],
        "hide_empty_amendment_columns": normalized["hide_empty_amendment_columns"],
    }


def canonical_to_books_algo_config(canonical_settings: Mapping[str, Any] | None) -> dict[str, object]:
    normalized = normalize_two_way_reco_settings(canonical_settings)
    return {
        "tax_amount_tol": normalized["pass1_tax_probable_tol"],
        "date_tolerance_days": normalized["pass1_date_probable_tol_days"],
        "fuzzy_inv_threshold": float(normalized["pass1_doc_number_probable_percent"]) / 100.0,
        "strip_leading_zeros": normalized["cleanup_doc_ignore_leading_zeros"],
        "strip_fy_suffix": normalized["cleanup_doc_ignore_fy_suffix"],
        "name_sim_high": float(normalized["scoring_name_similarity_high_percent"]) / 100.0,
        "name_sim_low": float(normalized["scoring_name_similarity_low_percent"]) / 100.0,
        "exact_score": normalized["pass2_exact_score"],
        "strong_score": normalized["pass2_strong_score"],
        "probable_score": normalized["pass2_probable_score"],
        "inv_value_exact_tol": normalized["pass1_doc_value_exact_tol"],
        "inv_value_strong_tol": normalized["pass1_doc_value_strong_tol"],
        "inv_value_probable_tol": normalized["pass1_doc_value_probable_tol"],
        "taxable_exact_tol": normalized["pass1_taxable_exact_tol"],
        "taxable_strong_tol": normalized["pass1_taxable_strong_tol"],
        "taxable_probable_tol": normalized["pass1_taxable_probable_tol"],
        "tax_exact_tol": normalized["pass1_tax_exact_tol"],
        "tax_strong_tol": normalized["pass1_tax_strong_tol"],
        "tax_probable_tol": normalized["pass1_tax_probable_tol"],
        "date_exact_tol_days": normalized["pass1_date_exact_tol_days"],
        "date_strong_tol_days": normalized["pass1_date_strong_tol_days"],
        "date_probable_tol_days": normalized["pass1_date_probable_tol_days"],
        "second_pass_use_probable": normalized["pass2_probable_use_scoring"],
        "second_pass_use_mismatch": normalized["pass2_mismatch_use_scoring"],
        "short_inv_max_len": normalized["cleanup_doc_short_length"],
        "enable_two_pass": normalized["pass3_enable_rerank"],
        "enable_orphan_clustering": normalized["pass3_enable_orphan_clustering"], "sales_reco_include_source_only_sheets": normalized["sales_reco_include_source_only_sheets"],
    }


def _get_profile(settings: Mapping[str, Any]) -> dict[str, Any]:
    profiles = dict(settings.get(RECO_SETTINGS_STORAGE_KEY, {}))
    profile = dict(profiles.get(TWO_WAY_RECO_PROFILE_ID, {}))
    if profile:
        return profile
    return {"schema_version": RECO_SETTINGS_SCHEMA_VERSION, "base_settings": dict(TWO_WAY_RECO_DEFAULTS), "kind_overrides": {kind: {} for kind in SUPPORTED_TWO_WAY_RECO_KINDS}, "advanced_open": False}


def _extract_legacy_canonical_settings(settings: Mapping[str, Any]) -> dict[str, object]:
    raw: dict[str, object] = {}
    for legacy_key, canonical_key in _LEGACY_KEY_MAP.items():
        value = _setting_value_by_alias(settings, legacy_key)
        if value is not None:
            raw[canonical_key] = _normalize_legacy_canonical_value(legacy_key, canonical_key, value)
    for key in _LEGACY_PARTY_NAME_KEYS:
        value = _setting_value_by_alias(settings, key)
        if value is not None:
            raw["export_party_name_source"] = value
            break
    return raw


def _resolve_legacy_advanced_open(settings: Mapping[str, Any], fallback: object) -> bool:
    for key in _LEGACY_ADVANCED_OPEN_KEYS:
        value = _setting_value_by_alias(settings, key)
        if value is not None:
            return bool(value)
    return bool(fallback)


def _coerce_value(key: str, value: Any, default: object) -> object:
    if key in RECO_EXCEL_OPTIONS:
        return normalize_reco_excel_option(key, value)
    if key == "unmatched_sheets_mode":
        return value if isinstance(value, str) and value in {"separate", "combined", "both", "none"} else default
    if key in _CANONICAL_BOOL_KEYS:
        return bool(value)
    if key in _CANONICAL_INT_KEYS:
        try:
            return max(0, int(float(value)))
        except Exception:
            return int(default)
    if key in _CANONICAL_FLOAT_KEYS:
        try:
            numeric = float(value)
        except Exception:
            numeric = float(default)
        return max(0.0, min(100.0, numeric)) if key in _PERCENT_KEYS else max(0.0, numeric)
    if key == "export_party_name_source":
        return normalize_party_name_source(value)
    if key == "document_type_match_mode":
        return normalize_document_type_match_mode(value)
    if key == "partywise_reco_mode":
        return normalize_partywise_reco_mode(value)
    if key == "variance_color_mode":
        return normalize_variance_color_mode(value)
    if key == "purchase_sysgen_validation_source":
        return normalize_purchase_sysgen_validation_source(value)
    return default


def normalize_purchase_sysgen_validation_source(value: Any) -> str:
    return "sysgen_gstr3b" if str(value or "").strip().lower() == "sysgen_gstr3b" else "none"


def _normalize_tier_triplet(values: dict[str, object], exact_key: str, strong_key: str, probable_key: str) -> None:
    exact = float(values[exact_key]); strong = max(exact, float(values[strong_key])); probable = max(strong, float(values[probable_key]))
    values[strong_key] = int(strong) if exact_key.endswith("_days") else strong
    values[probable_key] = int(probable) if exact_key.endswith("_days") else probable


def _normalize_score_triplet(values: dict[str, object]) -> None:
    exact = float(values["pass2_exact_score"]); strong = min(exact, float(values["pass2_strong_score"])); probable = min(strong, float(values["pass2_probable_score"]))
    values["pass2_strong_score"] = strong
    values["pass2_probable_score"] = probable


def _setting_value_by_alias(settings: Mapping[str, Any], key: str) -> Any:
    for candidate in (key, key.replace("_", " ")):
        if candidate in settings:
            return settings[candidate]
    return None


def _normalize_legacy_canonical_value(legacy_key: str, canonical_key: str, value: Any) -> Any:
    if canonical_key not in _PERCENT_KEYS:
        return value
    if legacy_key in {
        "purchase_reco_name_sim_high",
        "purchase_reco_name_sim_low",
        "books_reco_name_sim_high",
        "books_reco_name_sim_low",
        "purchase_reco_fuzzy_threshold",
        "books_reco_fuzzy_inv_threshold",
    }:
        try:
            numeric = float(value)
        except Exception:
            return value
        if 0.0 <= numeric <= 1.0:
            return numeric * 100.0
    return value


def _dict_diff(base: Mapping[str, Any], target: Mapping[str, Any]) -> dict[str, object]:
    return {key: deepcopy(value) for key, value in target.items() if base.get(key) != value}


__all__ = [
    "build_two_way_reco_effective_settings",
    "canonical_to_books_algo_config",
    "canonical_to_purchase_algo_config",
    "get_two_way_reco_setup_payload",
    "migrate_two_way_reco_settings",
    "normalize_two_way_reco_settings",
    "store_two_way_reco_settings",
]
