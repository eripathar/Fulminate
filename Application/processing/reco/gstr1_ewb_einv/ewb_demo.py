"""Compatibility facade for callers that still import the former EWB demo module."""

from __future__ import annotations

from . import ewb_core as _core

EWB_SOURCE_EWAY_PORTAL = _core.EWB_SOURCE_EWAY_PORTAL
EWB_SOURCE_GST_PORTAL = _core.EWB_SOURCE_GST_PORTAL
COMPARISON_GSTR1 = _core.COMPARISON_GSTR1
COMPARISON_BOOKS = _core.COMPARISON_BOOKS
ROBUST_RECOVERY_SCORE = _core.ROBUST_RECOVERY_SCORE
ROBUST_DATE_TOLERANCE_DAYS = _core.ROBUST_DATE_TOLERANCE_DAYS
EwbDemoResult = _core.EwbDemoResult
run_ewb_gstr1_demo = _core.run_ewb_gstr1_demo


def __getattr__(name: str):
    return getattr(_core, name)


__all__ = [
    "COMPARISON_BOOKS",
    "COMPARISON_GSTR1",
    "EWB_SOURCE_EWAY_PORTAL",
    "EWB_SOURCE_GST_PORTAL",
    "EwbDemoResult",
    "ROBUST_DATE_TOLERANCE_DAYS",
    "ROBUST_RECOVERY_SCORE",
    "run_ewb_gstr1_demo",
]
