from __future__ import annotations

from typing import Iterable, List, Sequence, Tuple

from Application.business_records.download_records import DownloadLaunchRecord
from Application.business_rules.download_rules import sort_period_tokens


def build_download_launch_record(
    *,
    periods: Iterable[str],
    browser_downloads: Sequence[Tuple[str, str]],
    api_return_types: Sequence[str],
    username: str,
    password: str,
    browser_choice: str,
    use_system_edge: bool,
    use_sidecar: bool,
    seed_gstin_folder: str,
) -> DownloadLaunchRecord:
    username = str(username or "").strip()
    password = str(password or "").strip()
    if not username or not password:
        raise ValueError("Please enter username and password")

    normalized_periods = sort_period_tokens(periods)
    if not normalized_periods:
        raise ValueError("No valid periods selected")

    normalized_browser_downloads: List[Tuple[str, str]] = [
        (str(return_type), str(download_mode))
        for return_type, download_mode in browser_downloads
        if str(return_type).strip() and str(download_mode).strip()
    ]
    normalized_api_return_types = [str(return_type) for return_type in api_return_types if str(return_type).strip()]
    if not normalized_browser_downloads and not normalized_api_return_types:
        raise ValueError("Please select at least one return type")

    return DownloadLaunchRecord(
        periods=normalized_periods,
        browser_downloads=normalized_browser_downloads,
        api_return_types=normalized_api_return_types,
        username=username,
        password=password,
        browser_choice=str(browser_choice or "pw").strip().lower() or "pw",
        use_system_edge=bool(use_system_edge),
        use_sidecar=bool(use_sidecar),
        seed_gstin_folder=str(seed_gstin_folder or "").strip(),
    )

