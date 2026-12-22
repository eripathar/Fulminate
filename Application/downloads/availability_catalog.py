from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple


CELL_STATE_AVAILABLE = "available"
CELL_STATE_MISSING = "missing"
CELL_STATE_CORRUPT = "corrupt"
CELL_STATE_PLACEHOLDER = "placeholder"
CELL_STATE_DISABLED = "disabled"


@dataclass(frozen=True)
class DownloadMatrixColumn:
    key: str
    group_label: str
    label: str
    actionable: bool
    visible: bool = True
    browser_download: Tuple[str, str] | None = None
    api_return_type: str | None = None
    phase: str = "current"


DOWNLOAD_MATRIX_COLUMNS: List[DownloadMatrixColumn] = [
    DownloadMatrixColumn("GSTR1_zip", "GSTR 1", "Zip", True, api_return_type="GSTR1"),
    DownloadMatrixColumn("GSTR1_pdf", "GSTR 1", "Pdf", True, browser_download=("GSTR1", "pdf")),
    DownloadMatrixColumn("GSTR2B_json", "GSTR 2B", "Json", True, api_return_type="GSTR2B"),
    DownloadMatrixColumn("GSTR2B_excel", "GSTR 2B", "Excel", True, browser_download=("GSTR2B", "excel")),
    DownloadMatrixColumn("GSTR2A_json", "GSTR 2A", "Json", True, api_return_type="GSTR2A"),
    DownloadMatrixColumn("GSTR3B_json", "GSTR 3B", "Json", True, api_return_type="GSTR3B"),
    DownloadMatrixColumn("GSTR3B_pdf", "GSTR 3B", "Pdf", True, browser_download=("GSTR3B", "pdf")),
    DownloadMatrixColumn("GSTR3B_sysgen_pdf", "GSTR 3B", "Sysgen", True, browser_download=("GSTR3B", "sysgen_pdf")),
    DownloadMatrixColumn("GSTR2X_pdf", "TDS and TCS", "Pdf", False, browser_download=("GSTR2X", "pdf")),
    DownloadMatrixColumn("ECL", "Ledgers", "ECL", True, browser_download=("ECL", "csv")),
    DownloadMatrixColumn("ECRL", "Ledgers", "ECrL", True, browser_download=("ECrL", "csv")),
    DownloadMatrixColumn("ECRR", "Ledgers", "ECRR", True, browser_download=("ECRR", "csv")),
    DownloadMatrixColumn("EINV", "EINV", "Phase 2", False, phase="phase_2"),
    DownloadMatrixColumn("EWB", "EWB", "Phase 2", False, phase="phase_2"),
]

DOWNLOAD_MATRIX_COLUMNS_BY_KEY: Dict[str, DownloadMatrixColumn] = {
    column.key: column for column in DOWNLOAD_MATRIX_COLUMNS
}

ACTIONABLE_DOWNLOAD_KEYS = {
    column.key for column in DOWNLOAD_MATRIX_COLUMNS if column.actionable
}

PLACEHOLDER_DOWNLOAD_KEYS = {
    column.key for column in DOWNLOAD_MATRIX_COLUMNS if not column.actionable
}

DIRECT_API_UNAVAILABLE = "This format requires Direct API, which is unavailable on this installation."


def requires_direct_api(return_type: str | None) -> bool:
    """GSTR-1 ZIP and GSTR-2B JSON have browser fallbacks."""
    return bool(return_type and return_type.strip().upper() not in {"GSTR1", "GSTR2B"})


def iter_download_groups(columns: Sequence[DownloadMatrixColumn] = DOWNLOAD_MATRIX_COLUMNS) -> List[tuple[str, List[DownloadMatrixColumn]]]:
    grouped: List[tuple[str, List[DownloadMatrixColumn]]] = []
    seen: Dict[str, List[DownloadMatrixColumn]] = {}
    order: List[str] = []
    for column in columns:
        if not column.visible:
            continue
        if column.group_label not in seen:
            seen[column.group_label] = []
            order.append(column.group_label)
        seen[column.group_label].append(column)
    for group_label in order:
        grouped.append((group_label, seen[group_label]))
    return grouped


def resolve_download_request_parts(selected_keys: Iterable[str]) -> tuple[list[list[str]], list[str]]:
    browser_downloads: list[list[str]] = []
    api_return_types: list[str] = []
    for key in selected_keys:
        column = DOWNLOAD_MATRIX_COLUMNS_BY_KEY.get(str(key))
        if column is None or not column.actionable:
            continue
        if column.browser_download is not None:
            browser_downloads.append([column.browser_download[0], column.browser_download[1]])
        if column.api_return_type:
            api_return_types.append(column.api_return_type)
    return browser_downloads, api_return_types
