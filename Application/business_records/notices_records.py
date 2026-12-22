from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NoticesLaunchRecord:
    download_dir: str
    gstin: str
    gstin_folder: str
    display_name: str = ""


@dataclass(frozen=True)
class NoticesSyncRecord:
    download_dir: str
    gstin: str
    gstin_folder: str


@dataclass(frozen=True)
class NoticesSummarizeRecord:
    case_dir: str


@dataclass(frozen=True)
class NoticesArtifactOpenRecord:
    case_dir: str
    prefix: str
    label: str


@dataclass(frozen=True)
class NoticesDashboardRecord:
    frontend_url: str
