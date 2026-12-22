"""Purchase-vs-2B reconciliation package exports."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .workflow import PurchaseRecoV2RunResult, reconcile_purchase_2b_v2

__all__ = ["PurchaseRecoV2RunResult", "reconcile_purchase_2b_v2"]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from .workflow import PurchaseRecoV2RunResult, reconcile_purchase_2b_v2

        exports = {
            "PurchaseRecoV2RunResult": PurchaseRecoV2RunResult,
            "reconcile_purchase_2b_v2": reconcile_purchase_2b_v2,
        }
        return exports[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
