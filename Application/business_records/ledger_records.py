from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class LedgerLaunchRecord:
    ledger_kind: str
    download_dir: str = ""
    gstin: str = ""
    gstin_folder: str = ""
    default_selected_fys: Tuple[str, ...] = ()
