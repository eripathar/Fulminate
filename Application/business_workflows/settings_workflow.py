from __future__ import annotations

import json
from threading import RLock
from uuid import uuid4
from datetime import date
from pathlib import Path
from typing import Any, Dict
SETTINGS_LOCK = RLock()

from Application.business_records.settings_records import SettingsSnapshot
from Application.processing.algo.v2.defaults import DEFAULT_NAME_SIM_HIGH, DEFAULT_NAME_SIM_LOW
from Application.processing.reco.common.two_way_reco_settings import (
    RECO_SETTINGS_ADVANCED_OPEN_KEY,
    RECO_SETTINGS_STORAGE_KEY,
    migrate_two_way_reco_settings,
)


SETTINGS_FILE_KEY_MAP: Dict[str, str] = {
    "storage_root": "storage root",
    "browser_choice": "browser choice",
    "use_system_edge": "use system edge",
    "use_sidecar": "use sidecar",
    "mcp_security_notice_suppressed": "mcp security notice suppressed",
    "playwright_missing_prompt_suppressed": "playwright missing prompt suppressed",
    "show_download_banner": "show_download_banner",
    "keep_browser_ready": "keep browser ready",
    "smoother_transitions": "smoother transitions",
    "skip_intro_screen": "skip intro screen",
    "respect_system_motion": "respect system motion",
    "upcoming_enabled": "upcoming enabled",
    "upcoming_updates_enabled": "upcoming updates enabled",
    "gstr2b_data_source": "gstr2b data source",
    "2b_vs_3b_claimed": "2b_vs_3b_claimed",
    "status_panel_source": "status panel source",
    "ecl_hide_full_zero_columns": "ecl hide full zero columns",
    "ecl_hide_total_columns": "ecl hide total columns",
    "ecrl_hide_full_zero_columns": "ecrl hide full zero columns",
    "ecrl_hide_total_columns": "ecrl hide total columns",
    "ecrl_colorful": "ecrl colorful",
    "excel_supplier_name_px": "excel supplier name px",
    "excel_invoice_number_px": "excel invoice number px",
    "excel_invoice_date_px": "excel invoice date px",
    "purchase_reco_hide_zero_cess": "purchase reco hide zero cess",
    "purchase_reco_hide_zero_igst": "purchase reco hide zero igst",
    "purchase_reco_match_tolerance": "purchase reco match tolerance",
    "purchase_reco_taxable_tolerance": "purchase reco taxable tolerance",
    "purchase_reco_date_tolerance_days": "purchase reco date tolerance days",
    "purchase_reco_fuzzy_threshold": "purchase reco fuzzy threshold",
    "purchase_reco_strip_leading_zeros": "purchase reco strip leading zeros",
    "purchase_reco_party_name_source": "purchase reco party name source",
    "purchase_reco_tax_amount_tol": "purchase reco tax amount tol",
    "purchase_reco_fuzzy_inv_threshold": "purchase reco fuzzy inv threshold",
    "purchase_reco_strip_fy_suffix": "purchase reco strip fy suffix",
    "purchase_reco_name_sim_high": "purchase reco name sim high",
    "purchase_reco_name_sim_low": "purchase reco name sim low",
    "purchase_reco_name_similarity_high_percent": "purchase reco name similarity high percent",
    "purchase_reco_name_similarity_low_percent": "purchase reco name similarity low percent",
    "purchase_reco_confirm_threshold": "purchase reco confirm threshold",
    "purchase_reco_probable_threshold": "purchase reco probable threshold",
    "purchase_reco_suggest_threshold": "purchase reco suggest threshold",
    "purchase_reco_value_tier_small_max": "purchase reco value tier small max",
    "purchase_reco_value_tier_large_min": "purchase reco value tier large min",
    "purchase_reco_value_tier_small_abs_tol": "purchase reco value tier small abs tol",
    "purchase_reco_value_tier_small_pct_tol": "purchase reco value tier small pct tol",
    "purchase_reco_value_tier_mid_pct_tol": "purchase reco value tier mid pct tol",
    "purchase_reco_value_tier_large_pct_tol": "purchase reco value tier large pct tol",
    "purchase_reco_short_inv_max_len": "purchase reco short inv max len",
    "purchase_reco_enable_two_pass": "purchase reco enable two pass",
    "purchase_reco_two_pass_min_score_delta": "purchase reco two pass min score delta",
    "purchase_reco_enable_orphan_clustering": "purchase reco enable orphan clustering",
    "purchase_reco_advanced_open": "purchase reco advanced open",
    "books_reco_party_name_source": "books reco party name source",
    "books_reco_advanced_open": "books reco advanced open",
    "gstr_reco_tolerance": "gstr reco tolerance",
    "default_from_month": "default from month",
    "default_from_year": "default from year",
    "default_to_month": "default to month",
    "default_to_year": "default to year",
    "default_client_username": "default client username",
    "chatbot_approval_mode": "chatbot approval mode",
    "theme_mode": "theme mode",
    "theme_accent": "theme accent",
    "captcha_save": "captcha save",
    "2b_conso_hide_zero_rows": "2b conso hide zero rows",
    "2b_conso_hide_cess_column": "2b conso hide cess column",
    "2b_conso_amendment_mode": "2b conso amendment mode",
    "2b_conso_validate_with_sysgen_gstr3b": "2b conso validate with sysgen gstr3b",
    "2b_conso_include_type_slicer": "2b conso include type slicer",
    "2b_conso_hide_empty_amendment_columns": "2b conso hide empty amendment columns",
    "conso_include_first_row_subtotals": "conso include first row subtotals",
    "gstr1_conso_validation_mode": "gstr1 conso validation mode",
    "gstr1_conso_zero_rows": "gstr1 conso zero rows",
    "gstr1_conso_zero_columns": "gstr1 conso zero columns",
    "purchase_reco_extra_sheets": "purchase reco extra sheets",
    "purchase_reco_exclude_rcm": "purchase reco exclude rcm",
    "purchase_reco_exclude_ineligible": "purchase reco exclude ineligible",
    "notices_llm_model": "notices llm model",
    "notices_llm_tuning": "notices llm tuning",
    "chat_llm_model": "chat llm model",
    "chat_llm_tuning": "chat llm tuning",
}
SETTINGS_FILE_KEY_MAP[RECO_SETTINGS_STORAGE_KEY] = RECO_SETTINGS_STORAGE_KEY.replace("_", " ")
SETTINGS_FILE_KEY_MAP[RECO_SETTINGS_ADVANCED_OPEN_KEY] = RECO_SETTINGS_ADVANCED_OPEN_KEY.replace("_", " ")
SETTINGS_FILE_KEY_MAP.update({key: key.replace("_", " ") for key in ("share_firm_name", "share_ca_phone", "share_ca_email")})
_LEGACY_NAME_SIM_HIGH = 0.90
_LEGACY_NAME_SIM_LOW = 0.75


def default_settings() -> Dict[str, Any]:
    today = date.today()
    fy_start = today.year if today.month >= 4 else today.year - 1
    return {
        "browser_choice": "edge",
        "use_system_edge": True,
        "use_sidecar": False,
        "playwright_missing_prompt_suppressed": False,
        "show_download_banner": True,
        "keep_browser_ready": False,
        "smoother_transitions": True,
        "skip_intro_screen": False,
        "respect_system_motion": False,
        "gstr2b_data_source": "ask",
        "status_panel_source": "files",
        "ecl_hide_full_zero_columns": False,
        "ecl_hide_total_columns": False,
        "ecrl_hide_full_zero_columns": False,
        "ecrl_hide_total_columns": False,
        "ecrl_colorful": False,
        "excel_supplier_name_px": 300,
        "excel_invoice_number_px": 100,
        "excel_invoice_date_px": 100,
        RECO_SETTINGS_STORAGE_KEY: {},
        RECO_SETTINGS_ADVANCED_OPEN_KEY: False,
        "gstr_reco_tolerance": 0.05,
        "default_from_month": "Apr",
        "default_from_year": str(fy_start),
        "default_to_month": "Mar",
        "default_to_year": str(fy_start + 1),
        "default_client_username": "",
        "chatbot_approval_mode": "smart",
        "theme_mode": "dark",
        "theme_accent": "teal",
        "2b_conso_hide_zero_rows": False,
        "2b_conso_hide_cess_column": False,
        "2b_conso_amendment_mode": "final",
        "2b_conso_validate_with_sysgen_gstr3b": True,
        "2b_conso_include_type_slicer": False,
        "2b_conso_hide_empty_amendment_columns": True,
        "conso_include_first_row_subtotals": True,
        "gstr1_conso_validation_mode": "live_formulas",
        "gstr1_conso_zero_rows": "show",
        "gstr1_conso_zero_columns": "show",
        "purchase_reco_extra_sheets": False,
        "purchase_reco_exclude_rcm": False,
        "purchase_reco_exclude_ineligible": False,
        "notices_llm_model": "gemma3:1b",
        "notices_llm_tuning": {
            "preset": "balanced",
            "temperature": 0.12,
            "top_p": 0.9,
            "top_k": 40,
            "num_ctx": 8192,
            "num_predict": 800,
            "repeat_penalty": 1.1,
        },
    }


def load_settings(settings_file: Path, legacy_settings_file: Path, *, read_only: bool = False) -> SettingsSnapshot:
    with SETTINGS_LOCK:
        return _load_settings(settings_file, legacy_settings_file, read_only=read_only)


def _load_settings(settings_file: Path, legacy_settings_file: Path, *, read_only: bool = False) -> SettingsSnapshot:
    defaults = default_settings()
    try:
        path = Path(settings_file)
        legacy = Path(legacy_settings_file)
        should_persist = False
        if read_only and not path.is_file():
            path = legacy
        elif (not path.exists() or not path.is_file()) and legacy.exists() and legacy.is_file():
            try:
                raw_legacy = legacy.read_text(encoding="utf-8-sig").strip()
                if raw_legacy:
                    path.write_text(raw_legacy, encoding="utf-8")
            except Exception:
                pass

        if not path.exists():
            return SettingsSnapshot(values=defaults)
        raw = path.read_text(encoding="utf-8-sig").strip()
        if not raw:
            return SettingsSnapshot(values=defaults)
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            return SettingsSnapshot(values=defaults)

        inverse_map = {value: key for key, value in SETTINGS_FILE_KEY_MAP.items()}
        inverse_map["show download banner"] = "show_download_banner"
        values: Dict[str, Any] = {}
        explicit_gstr1_validation_mode = obj.get("gstr1_conso_validation_mode")
        for key, value in obj.items():
            mapped_key = inverse_map.get(key, key)
            if isinstance(mapped_key, str):
                values[mapped_key] = value
        if explicit_gstr1_validation_mode is not None:
            values["gstr1_conso_validation_mode"] = explicit_gstr1_validation_mode
        for flag in ("upcoming_enabled", "upcoming_updates_enabled"):
            if flag in obj:
                values[flag] = obj[flag]

        if not str(values.get("default_client_username", "") or "").strip():
            for legacy_key in (
                "default client username",
                "last selected client username",
                "last_selected_client_username",
            ):
                legacy_value = str(values.get(legacy_key, "") or "").strip()
                if legacy_value:
                    values["default_client_username"] = legacy_value
                    break
        values["default_client_username"] = str(values.get("default_client_username", "") or "").strip()

        respect_system_motion_missing = "respect_system_motion" not in values
        for key, value in defaults.items():
            values.setdefault(key, value)
        should_persist = respect_system_motion_missing or should_persist
        legacy_values = dict(values)
        migrated_values = migrate_two_way_reco_settings(values)
        values.clear()
        values.update(migrated_values)
        should_persist = _migrate_reco_name_threshold_defaults(values) or should_persist
        should_persist = _sync_legacy_reco_name_threshold_aliases(values, legacy_values) or should_persist
        if should_persist and not read_only and path.exists():
            save_settings(path, values)
        return SettingsSnapshot(values=values)
    except Exception:
        return SettingsSnapshot(values=defaults)


def save_settings(settings_file: Path, settings: Dict[str, Any], *, baseline: dict | None = None) -> None:
    with SETTINGS_LOCK:
        if baseline is not None:
            current = dict(load_settings(settings_file, Path(settings_file).with_suffix(".json")).values)
            _merge_settings_changes(current, settings, baseline)
            settings = current
        _save_settings(settings_file, settings)


def _merge_settings_changes(current: dict, incoming: dict, baseline: dict) -> None:
    for key, value in incoming.items():
        if key in baseline and value == baseline[key]:
            continue
        if isinstance(value, dict) and isinstance(baseline.get(key), dict) and isinstance(current.get(key), dict):
            _merge_settings_changes(current[key], value, baseline[key])
        else:
            current[key] = value


def _save_settings(settings_file: Path, settings: Dict[str, Any]) -> None:
    path = Path(settings_file)
    if path.exists():
        raw = path.read_text(encoding="utf-8-sig").strip()
        if raw and not isinstance(json.loads(raw), dict):
            raise ValueError("Settings could not be read safely. Repair them before saving.")
    tmp = path.with_suffix(path.suffix + "." + uuid4().hex + ".tmp")
    from Application.storage_settings import preserve_storage_settings
    settings = preserve_storage_settings(path, settings)
    file_obj: Dict[str, Any] = {}
    for key, value in settings.items():
        file_key = SETTINGS_FILE_KEY_MAP.get(key, key.replace("_", " "))
        file_obj[file_key] = value
        if key in {"notices_llm_model", "notices_llm_tuning", "chat_llm_model", "chat_llm_tuning"}:
            file_obj[key] = value
    try:
        tmp.write_text(json.dumps(file_obj, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def get_default_client_username(settings: Dict[str, Any]) -> str:
    return str(settings.get("default_client_username", "") or "").strip()


def set_default_client_username(settings: Dict[str, Any], username: str) -> bool:
    normalized = str(username or "").strip()
    current = get_default_client_username(settings)
    if current == normalized:
        return False
    settings["default_client_username"] = normalized
    return True


def as_bool_setting(settings: Dict[str, Any], key: str, default: bool = False) -> bool:
    raw = settings.get(key, default)
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "y", "on"}
    if isinstance(raw, (int, float)):
        return bool(raw)
    return bool(default)


def resolve_theme_mode(settings: Dict[str, Any]) -> str:
    value = str(settings.get("theme_mode", "") or "").strip().lower()
    return value if value in {"system", "light", "dark"} else "dark"


def resolve_theme_accent(settings: Dict[str, Any]) -> str:
    value = str(settings.get("theme_accent", "") or "").strip().lower()
    return value if value in {"teal", "cobalt", "graphite"} else "teal"


def set_bool_setting(settings: Dict[str, Any], key: str, selected: bool) -> None:
    settings[key] = bool(selected)


def resolve_saved_browser_choice(settings: Dict[str, Any]) -> str:
    raw = str(settings.get("browser_choice", "") or "").strip().lower()
    if raw in {"pw", "edge", "chrome"}:
        return raw
    return "edge" if as_bool_setting(settings, "use_system_edge", False) else "pw"


def _migrate_reco_name_threshold_defaults(values: Dict[str, Any]) -> bool:
    changed = False
    if _is_same_float(values.get("purchase_reco_name_sim_high"), _LEGACY_NAME_SIM_HIGH) or _is_same_float(
        values.get("purchase_reco_name_similarity_high_percent"), _LEGACY_NAME_SIM_HIGH * 100
    ):
        values["purchase_reco_name_similarity_high_percent"] = DEFAULT_NAME_SIM_HIGH * 100
        changed = True
    if _is_same_float(values.get("purchase_reco_name_sim_low"), _LEGACY_NAME_SIM_LOW) or _is_same_float(
        values.get("purchase_reco_name_similarity_low_percent"), _LEGACY_NAME_SIM_LOW * 100
    ):
        values["purchase_reco_name_similarity_low_percent"] = DEFAULT_NAME_SIM_LOW * 100
        changed = True
    for prefix in ("purchase_reco", "books_reco"):
        high_key = f"{prefix}_name_sim_high"
        low_key = f"{prefix}_name_sim_low"
        if _is_same_float(values.get(high_key), _LEGACY_NAME_SIM_HIGH):
            values[high_key] = DEFAULT_NAME_SIM_HIGH
            changed = True
        if _is_same_float(values.get(low_key), _LEGACY_NAME_SIM_LOW):
            values[low_key] = DEFAULT_NAME_SIM_LOW
            changed = True
    return changed


def _sync_legacy_reco_name_threshold_aliases(values: Dict[str, Any], legacy_values: Dict[str, Any]) -> bool:
    changed = False
    purchase_high = _legacy_ratio_to_percent(_setting_value_by_alias(legacy_values, "purchase_reco_name_sim_high"))
    purchase_low = _legacy_ratio_to_percent(_setting_value_by_alias(legacy_values, "purchase_reco_name_sim_low"))
    books_high = _legacy_ratio(_setting_value_by_alias(legacy_values, "books_reco_name_sim_high"))
    books_low = _legacy_ratio(_setting_value_by_alias(legacy_values, "books_reco_name_sim_low"))

    if purchase_high is not None:
        target = DEFAULT_NAME_SIM_HIGH * 100 if _is_same_float(purchase_high, _LEGACY_NAME_SIM_HIGH * 100) else purchase_high
        changed = changed or values.get("purchase_reco_name_similarity_high_percent") != target
        values["purchase_reco_name_similarity_high_percent"] = target
    if purchase_low is not None:
        target = DEFAULT_NAME_SIM_LOW * 100 if _is_same_float(purchase_low, _LEGACY_NAME_SIM_LOW * 100) else purchase_low
        changed = changed or values.get("purchase_reco_name_similarity_low_percent") != target
        values["purchase_reco_name_similarity_low_percent"] = target
    if books_high is not None:
        target = DEFAULT_NAME_SIM_HIGH if _is_same_float(books_high, _LEGACY_NAME_SIM_HIGH) else books_high
        changed = changed or values.get("books_reco_name_sim_high") != target
        values["books_reco_name_sim_high"] = target
    if books_low is not None:
        target = DEFAULT_NAME_SIM_LOW if _is_same_float(books_low, _LEGACY_NAME_SIM_LOW) else books_low
        changed = changed or values.get("books_reco_name_sim_low") != target
        values["books_reco_name_sim_low"] = target

    profiles = dict(values.get(RECO_SETTINGS_STORAGE_KEY, {}))
    profile = dict(profiles.get("two_way_reco", {}))
    base_settings = dict(profile.get("base_settings", {}))
    high_percent = base_settings.get("scoring_name_similarity_high_percent")
    low_percent = base_settings.get("scoring_name_similarity_low_percent")
    if high_percent is not None:
        values.setdefault("purchase_reco_name_similarity_high_percent", float(high_percent))
        values.setdefault("books_reco_name_sim_high", float(high_percent) / 100.0)
    if low_percent is not None:
        values.setdefault("purchase_reco_name_similarity_low_percent", float(low_percent))
        values.setdefault("books_reco_name_sim_low", float(low_percent) / 100.0)
    return changed


def _setting_value_by_alias(values: Dict[str, Any], key: str) -> Any:
    for candidate in (key, key.replace("_", " ")):
        if candidate in values:
            return values[candidate]
    return None


def _legacy_ratio_to_percent(value: Any) -> float | None:
    ratio = _legacy_ratio(value)
    if ratio is None:
        return None
    return ratio * 100.0


def _legacy_ratio(value: Any) -> float | None:
    try:
        return float(value)
    except Exception:
        return None


def _is_same_float(value: Any, expected: float) -> bool:
    try:
        return abs(float(value) - expected) < 1e-9
    except Exception:
        return False
