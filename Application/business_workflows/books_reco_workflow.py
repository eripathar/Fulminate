"""Shared reconciliation setup, preferences and template operations."""
from pathlib import Path

from Application.business_workflows.processing_launch_workflow import (
    build_books_reco_period_rows_by_kind, export_books_reco_template,
)
from Application.business_workflows.settings_workflow import load_settings, save_settings
from Application.processing.ingestion.discovery import detect_fy_folders
from Application.processing.reco.common.two_way_reco_settings import (
    get_two_way_reco_setup_payload, normalize_two_way_reco_kind, store_two_way_reco_settings,
)


def load_reco_settings(app_root: Path) -> dict:
    return dict(load_settings(app_root / "app_settings.txt", app_root / "app_settings.json").values)


def setup_reconciliation(root: Path, folder: str, app_root: Path, kind: str) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    normalized = normalize_two_way_reco_kind(kind)
    profile = get_two_way_reco_setup_payload(load_reco_settings(app_root), normalized)
    fy = [] if normalized == "random_reco" else list(dict.fromkeys(
        str(item).strip() for item in detect_fy_folders(root, folder) if str(item).strip()))
    return {**profile, "fy_options": fy, "default_fy": fy[-1] if fy else "",
            "period_rows": build_books_reco_period_rows_by_kind(
                download_dir=root, gstin_folder=folder, fy_options=fy, reco_kind=kind) if fy else []}


def save_reconciliation_settings(app_root: Path, kind: str, effective: dict, advanced: bool) -> dict:
    settings = load_reco_settings(app_root)
    from copy import deepcopy
    baseline = deepcopy(settings)
    normalized = normalize_two_way_reco_kind(kind)
    stored = store_two_way_reco_settings(settings, normalized, effective, advanced_open=bool(advanced))
    if normalized == "purchase_vs_2b":
        for flag in ("purchase_reco_exclude_rcm", "purchase_reco_exclude_ineligible"):
            if flag in stored:
                settings[flag] = bool(stored[flag])
    save_settings(app_root / "app_settings.txt", settings, baseline=baseline)
    return {"saved": True, "effective_settings": stored,
            **get_two_way_reco_setup_payload(settings, normalized)}


def create_reconciliation_template(root: Path, folder: str, kind: str, name: str = "") -> Path:
    return Path(export_books_reco_template(download_dir=root, gstin_folder=folder,
                                          reco_kind=kind, template_name=name)).resolve()
