"""Lazy public exports for shared reconciliation helpers."""

from __future__ import annotations

from importlib import import_module


def matched_tier_total(counts: dict[str, int], matched_tiers: tuple[str, ...]) -> int:
    return int(sum(int(counts.get(key, 0)) for key in matched_tiers))


def build_tier_summary(counts: dict[str, int], matched_tiers: tuple[str, ...]) -> dict[str, int]:
    return {"matched_rows": matched_tier_total(counts, matched_tiers),
            **{key: int(value) for key, value in counts.items()}}


_EXPORT_MODULES = {
    "BOOKS_RECO_ALGO_ALIASES": "algo_config",
    "BOOKS_RECO_ALGO_BOOL_KEYS": "algo_config",
    "BOOKS_RECO_ALGO_DEFAULTS": "algo_config",
    "BOOKS_RECO_ALGO_FLOAT_KEYS": "algo_config",
    "BOOKS_RECO_ALGO_INT_KEYS": "algo_config",
    "BOOKS_RECO_PARTY_NAME_SOURCE_DEFAULT": "algo_config",
    "BOOKS_RECO_PARTY_NAME_SOURCE_KEEP_BOTH": "algo_config",
    "BOOKS_RECO_SETTINGS_BY_ALGO_KEY": "algo_config",
    "build_books_reco_algo_config_from_settings": "algo_config",
    "normalize_books_reco_algo_config": "algo_config",
    "normalize_books_reco_party_name_source": "algo_config",
    "store_books_reco_algo_config_in_settings": "algo_config",
    "MissingPeriodDownloadPlan": "missing_periods",
    "build_missing_period_download_plan": "missing_periods",
    "resolve_reco_output_path": "output_paths",
    "apply_books_reco_review_state": "review_state",
    "build_books_reco_review_state": "review_state",
    "build_books_reco_period_rows": "source_resolution",
    "find_latest_period_file": "source_resolution",
}

__all__ = ["matched_tier_total", "build_tier_summary", *_EXPORT_MODULES]


def __getattr__(name: str):
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(name)
    value = getattr(import_module(f"{__name__}.{module_name}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted((*globals(), *__all__))
