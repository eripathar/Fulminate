"""Shared ingestion helpers for the reshaped processing backend."""

from .discovery import detect_fy_folders, detect_gstin_folders, scan_fy_downloads
from .file_registry import build_file_registry
from .period_grouping import group_file_records_by_period, period_sort_key
from .periods import extract_period_from_name, get_fy_periods, period_to_fy
from .gstr2b_files import (
    gstr2b_json_preference_key,
    is_gstr2b_portal_split_json_name,
    pick_preferred_gstr2b_json,
)
from .split_files import SplitFileSet, identify_split_file_set, select_primary_records

__all__ = [
    "SplitFileSet",
    "build_file_registry",
    "detect_fy_folders",
    "detect_gstin_folders",
    "extract_period_from_name",
    "get_fy_periods",
    "gstr2b_json_preference_key",
    "group_file_records_by_period",
    "identify_split_file_set",
    "is_gstr2b_portal_split_json_name",
    "period_sort_key",
    "period_to_fy",
    "pick_preferred_gstr2b_json",
    "scan_fy_downloads",
    "select_primary_records",
]
