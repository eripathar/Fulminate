from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import FrozenSet


class BackendFeature(str, Enum):
    FORMULAS = "formulas"
    MERGED_RANGES = "merged_ranges"
    COMMENTS = "comments"
    DATA_VALIDATION = "data_validation"
    CONDITIONAL_FORMATTING = "conditional_formatting"
    TABLES = "tables"
    FREEZE_PANES = "freeze_panes"
    ROW_HEIGHTS = "row_heights"
    WIDTHS = "widths"
    SHEET_ORDER = "sheet_order"
    TAB_COLOR = "tab_color"
    GRIDLINE_VISIBILITY = "gridline_visibility"


class ExportRenderMode(str, Enum):
    FULL_FIDELITY = "full_fidelity"
    REDUCED_PROFILE = "reduced_profile"


class BackendResolutionPolicy(str, Enum):
    AUTO_FALLBACK = "auto_fallback"
    REDUCED_PROFILE_ALLOWED = "reduced_profile_allowed"
    HARD_ERROR = "hard_error"


@dataclass(frozen=True)
class BackendCapabilities:
    name: str
    supported_features: FrozenSet[BackendFeature]

    def supports(self, feature: BackendFeature) -> bool:
        return feature in self.supported_features
