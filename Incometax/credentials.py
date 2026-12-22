from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IncomeTaxCredentials:
    login: str
    password: str
