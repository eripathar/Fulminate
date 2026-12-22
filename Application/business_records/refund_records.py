from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class InvertedRefundLaunchRecord:
    download_dir: str
    gstin_folder: str
    gstin: str
    fy: str
    periods: Tuple[str, ...]
    higher_rate: float
    lower_rate: float
