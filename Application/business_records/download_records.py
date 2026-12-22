from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple


@dataclass(frozen=True)
class DownloadLaunchRecord:
    periods: List[str] = field(default_factory=list)
    browser_downloads: List[Tuple[str, str]] = field(default_factory=list)
    api_return_types: List[str] = field(default_factory=list)
    username: str = ""
    password: str = ""
    browser_choice: str = "pw"
    use_system_edge: bool = False
    use_sidecar: bool = False
    seed_gstin_folder: str = ""

