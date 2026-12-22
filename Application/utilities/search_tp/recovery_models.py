from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PanRegistrationMatch:
    gstin: str
    state_code: str
    state_name: str
    legal_name: str
    trade_name: str
    status: str


@dataclass(frozen=True)
class RecoveryAudit:
    original_input: str
    recovered_gstin: str = ""
    method: str = ""
    pattern: str = ""
    changed_positions: str = ""
    pan_used: str = ""
    portal_status: str = ""
    accepted: bool = False
    error: str = ""
