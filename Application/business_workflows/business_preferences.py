"""Shared business preference values and storage aliases for UI adapters."""
from Application.business_workflows.settings_workflow import (
    as_bool_setting, resolve_theme_accent, resolve_theme_mode,
)

STORAGE_KEYS = {
    "two_b_conso_amendment_mode": "2b_conso_amendment_mode",
    "two_b_conso_validate_with_sysgen_gstr3b": "2b_conso_validate_with_sysgen_gstr3b",
    "two_b_conso_include_type_slicer": "2b_conso_include_type_slicer",
    "two_b_conso_hide_empty_amendment_columns": "2b_conso_hide_empty_amendment_columns",
}
BOOL_DEFAULTS = {
    "smoother_transitions": True, "respect_system_motion": False,
    "two_b_conso_validate_with_sysgen_gstr3b": True,
    "two_b_conso_hide_empty_amendment_columns": True, "two_b_conso_include_type_slicer": False, "conso_include_first_row_subtotals": True,
}


def business_preference_values(settings: dict) -> dict:
    amendment = str(settings.get("2b_conso_amendment_mode") or "final").strip().lower()
    validation = str(settings.get("gstr1_conso_validation_mode") or "live_formulas").strip().lower()
    zero_modes = {key: str(settings.get(key) or "show").strip().lower() for key in ("gstr1_conso_zero_rows", "gstr1_conso_zero_columns")}
    return {
        **{key: as_bool_setting(settings, STORAGE_KEYS.get(key, key), default)
           for key, default in BOOL_DEFAULTS.items()},
        "theme_mode": resolve_theme_mode(settings), "theme_accent": resolve_theme_accent(settings),
        "two_b_conso_amendment_mode": amendment if amendment in {"final", "differential", "raw"} else "final",
        "gstr1_conso_validation_mode": validation if validation in {"live_formulas", "calculated_export"} else "live_formulas",
        **{key: value if value in {"show", "hide", "omit"} else "show" for key, value in zero_modes.items()},
    }


def apply_business_preferences(settings: dict, changes: dict) -> None:
    # Callers validate their exposed request fields; runtime preferences are not
    # included in this operation.
    allowed = {*BOOL_DEFAULTS, "theme_mode", "theme_accent", "two_b_conso_amendment_mode", "gstr1_conso_validation_mode", "gstr1_conso_zero_rows", "gstr1_conso_zero_columns"}
    for key, value in changes.items():
        if key in allowed and value is not None:
            settings[STORAGE_KEYS.get(key, key)] = bool(value) if key in BOOL_DEFAULTS else value
