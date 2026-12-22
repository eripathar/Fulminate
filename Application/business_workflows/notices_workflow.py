from __future__ import annotations

from pathlib import Path

from Application.business_records.notices_records import (
    NoticesArtifactOpenRecord,
    NoticesDashboardRecord,
    NoticesLaunchRecord,
    NoticesSummarizeRecord,
    NoticesSyncRecord,
)


def build_notices_launch_record(
    *,
    download_dir: Path,
    gstin: str,
    gstin_folder: str,
    display_name: str,
) -> NoticesLaunchRecord:
    folder = str(gstin_folder or "").strip()
    if not folder:
        raise ValueError("No GSTIN folder detected. Login and download files first.")
    return NoticesLaunchRecord(
        download_dir=str(download_dir),
        gstin=str(gstin or "").strip(),
        gstin_folder=folder,
        display_name=str(display_name or "").strip(),
    )


def build_notices_sync_record(*, download_dir: Path, gstin: str, gstin_folder: str) -> NoticesSyncRecord:
    launch = build_notices_launch_record(
        download_dir=download_dir,
        gstin=gstin,
        gstin_folder=gstin_folder,
        display_name="",
    )
    return NoticesSyncRecord(
        download_dir=launch.download_dir,
        gstin=launch.gstin,
        gstin_folder=launch.gstin_folder,
    )


def build_notices_summarize_record(*, case_dir: Path) -> NoticesSummarizeRecord:
    case_path = Path(case_dir)
    if not str(case_path).strip():
        raise ValueError("Select a case first.")
    return NoticesSummarizeRecord(case_dir=str(case_path))


def build_notices_artifact_open_record(*, case_dir: Path, prefix: str, label: str) -> NoticesArtifactOpenRecord:
    case_path = Path(case_dir)
    if not str(case_path).strip():
        raise ValueError("Select a case first.")
    return NoticesArtifactOpenRecord(
        case_dir=str(case_path),
        prefix=str(prefix or "").strip(),
        label=str(label or "").strip(),
    )


def build_notices_dashboard_record(frontend_url: str) -> NoticesDashboardRecord:
    url = str(frontend_url or "").strip()
    if not url:
        raise ValueError("Notices frontend URL is not configured.")
    return NoticesDashboardRecord(frontend_url=url)
