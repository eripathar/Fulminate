"""Select verified filed Table 4(A)(5) amounts for a 2B validation workbook."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from Application.processing.clients.folders import extract_gstin_from_folder
from Application.processing.parsers.gstr3b_filed_pdf import parse_filed_gstr3b_pdf
from Application.processing.parsers.gstr3b_filing_status import derive_gstr3b_filing_status
from Application.processing.parsers.gstr3bjson_full_helpers import _unwrap
from Application.processing.parsers.numeric import verified_amount
from Application.processing.source_files.select_files import SelectedFiles, select_files


@dataclass(frozen=True)
class FiledOtherITC:
    detail: str
    amounts: tuple[float, ...] = ()


_UNAVAILABLE = FiledOtherITC("Filed 3B unavailable")
_ARN = re.compile(r"[A-Z]{2}\d{12}[A-Z0-9]")


def _from_pdf(path: Path, gstin: str, period: str) -> FiledOtherITC:
    try:
        filed = parse_filed_gstr3b_pdf(path)
    except Exception:
        return FiledOtherITC("Filed PDF unreadable")
    if (filed.record.gstin, filed.record.period_code) != (gstin, period) or not _ARN.fullmatch(filed.arn.strip().upper()):
        return FiledOtherITC("PDF filing identity unverified")
    if filed.all_other_itc is None:
        return FiledOtherITC("Filed PDF 4A(5) unavailable")
    return FiledOtherITC("Filed PDF", filed.all_other_itc)


def _from_json(payload: dict) -> FiledOtherITC:
    if derive_gstr3b_filing_status(payload) != "FILED":
        return FiledOtherITC("JSON filing unverified")
    summary, _ = _unwrap(payload)
    eligible = summary.get("itc_elg")
    available = eligible.get("itc_avl") if isinstance(eligible, dict) else None
    if isinstance(available, list):
        rows = [row for row in available if isinstance(row, dict) and str(row.get("ty", "")).strip().upper() == "OTH"]
        if len(rows) == 1:
            amounts = tuple(amount for key in ("iamt", "camt", "samt", "csamt")
                            if (amount := verified_amount(rows[0].get(key))) is not None)
            if len(amounts) == 4:
                return FiledOtherITC("Filed JSON", amounts)
    return FiledOtherITC("Filed JSON 4A(5) unavailable")


def _select(root: Path, folder: str, periods: list[str], file_format: str) -> SelectedFiles | None:
    try:
        return select_files(root, folder, periods, "GSTR3B", file_format,
                            filed_only=file_format == "pdf", register=False)
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def load_filed_other_itc(root: Path, folder: str, periods: list[str]) -> dict[str, FiledOtherITC]:
    gstin = extract_gstin_from_folder(folder)
    pdfs = _select(root, folder, periods, "pdf")
    results = {period: _UNAVAILABLE for period in periods}
    if pdfs is None:
        results = dict.fromkeys(periods, FiledOtherITC("Filed PDF lookup failed"))
    else:
        for period, paths in pdfs.files.items():
            results[period] = _from_pdf(paths[0], gstin, period)

    unresolved = [period for period, result in results.items() if not result.amounts]
    if not unresolved:
        return results
    json_files = _select(root, folder, unresolved, "json")
    if json_files is None:
        return {period: FiledOtherITC("Filed source lookup failed") if result is _UNAVAILABLE else result
                for period, result in results.items()}
    for period, paths in json_files.files.items():
        # The shared selector has checked both GSTIN and return period against the originals.
        payload = json_files.validated[paths[0]].payload
        fallback = _from_json(payload or {})
        if fallback.amounts or results[period] is _UNAVAILABLE:
            results[period] = fallback
    return results
