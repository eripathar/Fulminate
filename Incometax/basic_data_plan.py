from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from Incometax.models import IncomeTaxBasicDataItem

IncomeTaxRunSource = Literal["ui", "schedule", "mcp", "chat", "agent"]

_ITEM_ORDER: tuple[IncomeTaxBasicDataItem, ...] = ("prefill", "26as", "ais_tis")


@dataclass(frozen=True)
class IncomeTaxBasicDataPlan:
    login_id: str
    assessment_year: str
    items: tuple[IncomeTaxBasicDataItem, ...]
    source: IncomeTaxRunSource = "ui"
    client_id: str = ""
    portal_type: Literal["IT"] = "IT"
    safe_client_label: str = ""
    credential_login_id: str = ""

    @property
    def item_labels(self) -> tuple[str, ...]:
        return tuple(basic_data_item_label(item) for item in self.items)


def create_basic_data_plan(
    *,
    login_id: str,
    assessment_year: str,
    items: list[IncomeTaxBasicDataItem],
    source: IncomeTaxRunSource = "ui",
    client_id: str = "",
    safe_client_label: str = "",
    credential_login_id: str = "",
) -> IncomeTaxBasicDataPlan:
    clean_login_id = str(login_id or "").strip()
    clean_ay = str(assessment_year or "").strip()
    selected = tuple(item for item in _ITEM_ORDER if item in set(items or []))
    return IncomeTaxBasicDataPlan(
        login_id=clean_login_id,
        assessment_year=clean_ay,
        items=selected,
        source=source,
        client_id=str(client_id or "").strip(),
        safe_client_label=str(safe_client_label or "").strip(),
        credential_login_id=str(credential_login_id or "").strip(),
    )


def basic_data_item_label(item: IncomeTaxBasicDataItem) -> str:
    if item == "26as":
        return "26AS"
    if item == "ais_tis":
        return "AIS & TIS"
    if item == "prefill":
        return "Prefill JSON"
    return str(item)
