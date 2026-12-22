from __future__ import annotations

from typing import Iterable, List, Mapping, Tuple

from Application.business_rules.period_rules import sort_periods_fiscal


_BROWSER_FLAG_TO_DOWNLOAD = (
    ("einvoice", ("EINV", "excel")),
    ("ewaybill", ("EWB", "all")),
    ("gstr2b_json", ("GSTR2B", "json")),
    ("gstr2b_excel", ("GSTR2B", "excel")),
    ("gstr1", ("GSTR1", "pdf")),
    ("gstr3b", ("GSTR3B", "pdf")),
    ("gstr3b_sysgen", ("GSTR3B", "sysgen_pdf")),
    ("tds_tcs_credit_received", ("GSTR2X", "pdf")),
)

_API_FLAG_TO_RETURN = (
    ("api_gstr1", "GSTR1"),
    ("api_gstr2a", "GSTR2A"),
    ("api_gstr2b", "GSTR2B"),
    ("api_gstr3b", "GSTR3B"),
)


def sort_period_tokens(periods: Iterable[str]) -> List[str]:
    return sort_periods_fiscal(periods)


def resolve_browser_downloads(flag_map: Mapping[str, bool]) -> List[Tuple[str, str]]:
    return [download for key, download in _BROWSER_FLAG_TO_DOWNLOAD if bool(flag_map.get(key))]


def resolve_api_return_types(flag_map: Mapping[str, bool]) -> List[str]:
    return [return_type for key, return_type in _API_FLAG_TO_RETURN if bool(flag_map.get(key))]
