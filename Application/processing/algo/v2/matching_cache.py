"""Run-local reusable row features for v2 scoring.

The cache is deliberately keyed by (dataset_id, row_id) while lookup uses the
row object's identity.  This prevents the common ``books:1`` / ``gstr2b:1``
collision and keeps the matcher contracts unchanged.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass

from .records import RecoDataset, RecoRow


@dataclass(frozen=True)
class RowMatchFeatures:
    dataset_id: str
    row_id: str
    supplier_name_upper: str
    supplier_name_normalized: str
    supplier_name_normalized_no_spaces: str
    total_tax: float
    invoice_value_total: float
    declared_invoice_value: float | None
    invoice_value_provenance: str | None
    taxable_value: float
    invoice_date: object
    source_order_key: int


class RunMatchFeatureCache:
    def __init__(self, datasets: list[RecoDataset]) -> None:
        from .cascade_shared import row_source_order
        from .scoring_signals import _normalize_name_for_similarity

        self.by_key: dict[tuple[str, str], RowMatchFeatures] = {}
        self._by_identity: dict[int, RowMatchFeatures] = {}
        for dataset in datasets:
            for row in dataset.rows:
                upper = str(row.supplier_name or "").upper().strip()
                normalized = _normalize_name_for_similarity(upper)
                feature = RowMatchFeatures(
                    dataset_id=dataset.dataset_id,
                    row_id=row.row_id,
                    supplier_name_upper=upper,
                    supplier_name_normalized=normalized,
                    supplier_name_normalized_no_spaces=normalized.replace(" ", ""),
                    total_tax=row.total_tax,
                    invoice_value_total=row.invoice_value_total,
                    declared_invoice_value=row.declared_invoice_value,
                    invoice_value_provenance=row.invoice_value_provenance,
                    taxable_value=row.taxable_value,
                    invoice_date=row.invoice_date,
                    source_order_key=row_source_order(row.row_id),
                )
                self.by_key[(dataset.dataset_id, row.row_id)] = feature
                self._by_identity[id(row)] = feature

    def feature_for(self, row: RecoRow) -> RowMatchFeatures | None:
        return self._by_identity.get(id(row))


_ACTIVE_CACHE: ContextVar[RunMatchFeatureCache | None] = ContextVar("v2_run_match_feature_cache", default=None)


def install_run_feature_cache(datasets: list[RecoDataset]):
    return _ACTIVE_CACHE.set(RunMatchFeatureCache(datasets))


def reset_run_feature_cache(token) -> None:
    _ACTIVE_CACHE.reset(token)


def feature_for(row: RecoRow) -> RowMatchFeatures | None:
    cache = _ACTIVE_CACHE.get()
    return cache.feature_for(row) if cache else None


def both_invoice_values_stated(left: RecoRow | RowMatchFeatures, right: RecoRow | RowMatchFeatures) -> bool:
    return (
        left.invoice_value_provenance == right.invoice_value_provenance == "supplied"
        and left.declared_invoice_value is not None
        and right.declared_invoice_value is not None
    )


def stated_value_gap(row_a: RecoRow, row_b: RecoRow) -> float:
    """Tie-breaker for otherwise equal candidates; zero unless both sources state a value."""
    return abs(invoice_value_gap(row_a, row_b)[0]) if both_invoice_values_stated(row_a, row_b) else 0.0


def invoice_value_gap(row_a: RecoRow, row_b: RecoRow) -> tuple[float, bool]:
    left = feature_for(row_a) or row_a
    right = feature_for(row_b) or row_b
    if both_invoice_values_stated(left, right):
        return left.declared_invoice_value - right.declared_invoice_value, False
    tracked = left.invoice_value_provenance is not None or right.invoice_value_provenance is not None
    return left.invoice_value_total - right.invoice_value_total, tracked
