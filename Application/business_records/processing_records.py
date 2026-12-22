from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class ConsoLaunchRecord:
    gstin_folder: str
    periods: List[str] = field(default_factory=list)
    plan: Dict[str, bool] = field(default_factory=dict)
    username: str = ""
    password: str = ""


@dataclass(frozen=True)
class MissingDownloadRunRecord:
    periods: List[str] = field(default_factory=list)
    browser_downloads: List[Tuple[str, str]] = field(default_factory=list)
    api_return_types: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class RecoLaunchRecord:
    gstin_folder: str
    fy: str
    kind: str


@dataclass(frozen=True)
class PurchaseRecoPeriodRowRecord:
    period: str
    label: str
    status: str
    selected: bool
    selectable: bool


@dataclass(frozen=True)
class PurchaseRecoLaunchRecord:
    gstin_folder: str
    fy: str
    periods: List[str] = field(default_factory=list)
    purchase_file: str = ""
    has_tally_rows: bool = False
    algo_config: Dict[str, Any] = field(default_factory=dict)
    party_name_source: str = "auto"


@dataclass(frozen=True)
class PortalCompareLaunchRecord:
    username: str
    password: str
    selected_folder: str = ""

