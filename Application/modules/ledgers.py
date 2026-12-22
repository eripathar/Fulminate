from __future__ import annotations

from pathlib import Path
from typing import Any

from Application.modules.contracts import ActivitySource


_REQUIRED_PATHS = (
    "ledgers/cashledger/ecl_downloader.py",
    "ledgers/creditledger/ecrl_downloader.py",
    "ledgers/reversalreclaim/ecrr_downloader.py",
    "downloads/ledger_downloads.py",
    "sidecar/routes/ledgers.py",
)


def verify_installation() -> None:
    application_root = Path(__file__).resolve().parents[1]
    missing = [name for name in _REQUIRED_PATHS if not (application_root / name).is_file()]
    if missing:
        raise ModuleNotFoundError(f"Missing Ledgers implementation: {', '.join(missing)}")


def load_routers() -> tuple[Any, ...]:
    from Application.sidecar.routes.ledgers import router as ledgers_router

    return (ledgers_router,)


def load_activity_sources() -> tuple[ActivitySource, ...]:
    from Application.sidecar.routes.ledgers import _JOBS

    return (ActivitySource("ledger", "Ledger export", _JOBS),)
