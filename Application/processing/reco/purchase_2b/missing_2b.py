"""Purchase-specific wrapper over the common reco missing-period planner."""

from __future__ import annotations

from Application.processing.reco.missing_periods import MissingPeriodDownloadPlan as Missing2BDownloadPlan
from Application.processing.reco.missing_periods import build_missing_period_download_plan


def build_missing_2b_download_plan(*, selected_periods, period_has_2b):
    return build_missing_period_download_plan(
        selected_periods=selected_periods,
        period_has_source=period_has_2b,
        payload_label="GSTR2B JSON",
        return_label="GSTR2B",
    )
