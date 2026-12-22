from __future__ import annotations

from Application.processing.algo.v2.defaults import (
    SIG_DATE_EXACT,
    SIG_DATE_PROBABLE,
    SIG_DATE_STRONG,
    SIG_GSTIN_EXACT,
    SIG_INV_EXACT_CLEANUP,
    SIG_INV_EXACT_NORM,
    SIG_INV_EXACT_RAW,
    SIG_INV_FUZZY,
    SIG_INV_VALUE_EXACT,
    SIG_INV_VALUE_PROBABLE,
    SIG_INV_VALUE_STRONG,
    SIG_NAME_EXACT,
    SIG_NAME_HIGH_SIM,
    SIG_TAX_EXACT,
    SIG_TAX_PROBABLE,
    SIG_TAX_STRONG,
    SIG_VAL_EXACT,
    SIG_VAL_PROBABLE,
    SIG_VAL_STRONG,
)
from Application.processing.algo.v2.scoring_signals import list_live_score_weights
from .import_matching import IMPORT_BOOST

_PURCHASE_SCORE_WEIGHT_META: tuple[tuple[str, str, str], ...] = (
    (SIG_GSTIN_EXACT, "Identity", "GSTIN exact"),
    (SIG_INV_EXACT_RAW, "Identity", "Invoice exact raw"),
    (SIG_INV_EXACT_NORM, "Identity", "Invoice exact normalized"),
    (SIG_INV_EXACT_CLEANUP, "Identity", "Invoice cleanup"),
    (SIG_INV_FUZZY, "Identity", "Invoice fuzzy"),
    (SIG_INV_VALUE_EXACT, "Invoice / Tax", "Invoice value exact"),
    (SIG_INV_VALUE_STRONG, "Invoice / Tax", "Invoice value strong"),
    (SIG_INV_VALUE_PROBABLE, "Invoice / Tax", "Invoice value probable"),
    (SIG_TAX_EXACT, "Invoice / Tax", "Tax exact"),
    (SIG_TAX_STRONG, "Invoice / Tax", "Tax strong"),
    (SIG_TAX_PROBABLE, "Invoice / Tax", "Tax probable"),
    (SIG_VAL_EXACT, "Date / Name", "Taxable exact"),
    (SIG_VAL_STRONG, "Date / Name", "Taxable strong"),
    (SIG_VAL_PROBABLE, "Date / Name", "Taxable probable"),
    (SIG_DATE_EXACT, "Date / Name", "Date exact"),
    (SIG_DATE_STRONG, "Date / Name", "Date strong"),
    (SIG_DATE_PROBABLE, "Date / Name", "Date probable"),
    (SIG_NAME_EXACT, "Date / Name", "Name exact"),
    (SIG_NAME_HIGH_SIM, "Date / Name", "Name high sim"),
)


def build_purchase_reco_score_weights(*, include_import_boost: bool = False) -> list[dict[str, object]]:
    weight_map = {name: weight for name, weight in list_live_score_weights()}
    groups: dict[str, list[dict[str, str]]] = {
        "Identity": [],
        "Invoice / Tax": [],
        "Date / Name": [],
    }
    for signal_name, group_title, label in _PURCHASE_SCORE_WEIGHT_META:
        weight = weight_map.get(signal_name)
        if weight is None:
            continue
        groups[group_title].append(
            {
                "label": label,
                "weight": _format_weight(weight),
            }
        )
    result = [{"title": title, "items": items} for title, items in groups.items()]
    if include_import_boost:
        result.append({"title": "Import Boost", "items": [{"label": "Import boost", "weight": _format_weight(IMPORT_BOOST)}]})
    return result


def _format_weight(value: float) -> str:
    numeric = round(float(value or 0.0), 4)
    return f"{numeric:+.1f}" if numeric > 0 else "0.0"


__all__ = ["build_purchase_reco_score_weights"]
