"""Reconciliation of outward sales with E-Way Bills and E-Invoices.

Available in the app: service.py compares GSTR-1 or a Sales Register
with E-Way Bill data. E-Invoice can be selected on the same page, but
is not included in the current reconciliation run.

Three-way reconciliation (work in progress): workflow.py and pipeline.py
are intended to compare GSTR-1, E-Way Bills, and E-Invoices together.
The app does not currently run this engine.
TODO: Complete and verify the three-way reconciliation before use.

Some files support both workflows. Check their callers before moving or
removing them.
"""

from .models import (
    GSTR1EwbEInvRecoRunResult,
    MissingRecoSourcesError,
    RecoInputError,
    RecoOutput,
    ResolvedRecoSources,
)
from .workflow import reconcile_gstr1_ewb_einv_from_downloads

__all__ = [
    "GSTR1EwbEInvRecoRunResult",
    "MissingRecoSourcesError",
    "RecoInputError",
    "RecoOutput",
    "ResolvedRecoSources",
    "reconcile_gstr1_ewb_einv_from_downloads",
]
