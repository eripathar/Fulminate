"""Common plain-data missing-period planning helpers for reco workflows."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence


@dataclass(frozen=True)
class MissingPeriodDownloadPlan:
    missing_periods: list[str]
    labels: str
    payload: dict[str, list[str]]
    return_label: str


def build_missing_period_download_plan(
    *,
    selected_periods: Sequence[str],
    period_has_source: Mapping[str, bool],
    payload_label: str,
    return_label: str,
) -> MissingPeriodDownloadPlan | None:
    missing_periods = [str(period) for period in selected_periods if not bool(period_has_source.get(str(period), False))]
    if not missing_periods:
        return None
    return MissingPeriodDownloadPlan(
        missing_periods=list(missing_periods),
        labels=", ".join(_format_period(period) for period in missing_periods),
        payload={str(payload_label): list(missing_periods)},
        return_label=str(return_label or payload_label),
    )


def _format_period(period: str) -> str:
    month_map = {
        "01": "Jan",
        "02": "Feb",
        "03": "Mar",
        "04": "Apr",
        "05": "May",
        "06": "Jun",
        "07": "Jul",
        "08": "Aug",
        "09": "Sep",
        "10": "Oct",
        "11": "Nov",
        "12": "Dec",
    }
    text = str(period or "").strip()
    mm = text[:2]
    yyyy = text[2:]
    return f"{month_map.get(mm, mm)} {yyyy[2:]}" if len(yyyy) == 4 else text
