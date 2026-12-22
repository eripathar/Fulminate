from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from Application.constants import PERIOD_MAX_YEAR, PERIOD_MIN_YEAR
from Application.tool_runtime.contracts import ToolCallProposal
from Application.tool_runtime.schemas import PeriodSelection

DEFAULT_TIMEZONE = "Asia/Kolkata"


class PeriodResolutionError(ValueError):
    pass


def validate_period(value: object) -> str:
    period = str(value or "").strip()
    if len(period) != 6 or not period.isdigit():
        raise PeriodResolutionError("Periods must use MMYYYY.")
    month, year = int(period[:2]), int(period[2:])
    if not 1 <= month <= 12 or not PERIOD_MIN_YEAR <= year <= PERIOD_MAX_YEAR:
        raise PeriodResolutionError(f"Invalid GST period: {period}.")
    return period


def _month_token(year: int, month: int) -> str:
    return f"{month:02d}{year:04d}"


def resolve_periods(
    selection: PeriodSelection | None,
    proposal: ToolCallProposal,
    *,
    now: datetime | None = None,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> tuple[str, ...]:
    if selection is None:
        if proposal.source in {"ui", "chat"} and proposal.context and proposal.context.topbar_periods:
            return tuple(validate_period(item) for item in proposal.context.topbar_periods)
        raise PeriodResolutionError("Choose a GST period before running this tool.")

    # Schedules expand their own policies; direct calls must not have named months silently replaced.
    if proposal.source != "schedule":
        if selection.policy == "from_month_to_run_date":
            raise PeriodResolutionError("from_month_to_run_date is available only to schedules. Use explicit periods.")
        if selection.policy != "explicit" and selection.periods:
            raise PeriodResolutionError(f"{selection.policy} does not take periods. Use the explicit policy to name months.")

    if selection.policy == "explicit":
        return tuple(validate_period(item) for item in selection.periods)
    if selection.policy == "topbar_snapshot":
        if proposal.source not in {"ui", "chat"}:
            raise PeriodResolutionError("MCP and scheduled calls cannot use topbar period context.")
        if proposal.context is None or not proposal.context.topbar_periods:
            raise PeriodResolutionError("The submitted request has no topbar period snapshot.")
        return tuple(validate_period(item) for item in proposal.context.topbar_periods)

    current = now or datetime.now(ZoneInfo(timezone_name))
    if current.tzinfo is None:
        current = current.replace(tzinfo=ZoneInfo(timezone_name))
    current = current.astimezone(ZoneInfo(timezone_name))
    year, month = current.year, current.month
    if selection.policy == "previous_month":
        if month == 1:
            year, month = year - 1, 12
        else:
            month -= 1
    return (_month_token(year, month),)
