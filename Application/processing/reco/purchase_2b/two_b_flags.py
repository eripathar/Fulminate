"""Interpret source flags consistently for Purchase Reco matching and totals."""

from __future__ import annotations

import pandas as pd

from Application.processing.algo.v2.prologue_tax_basis import round2

_RCM_CODES = {"Y": "Y", "YES": "Y", "N": "N", "NO": "N"}
_ITC_CODES = {
    **_RCM_CODES,
    "AVAILABLE": "Y", "ELIGIBLE": "Y", "1": "Y",
    "NOT AVAILABLE": "N", "INELIGIBLE": "N", "0": "N",
}
_FLAG_CODES = {"reverse_charge": _RCM_CODES, "itc_available": _ITC_CODES}
TWO_B_TAX_COLUMNS = ("IGST", "CGST", "SGST", "Cess")


def recognized_flag(value: object, field: str) -> str:
    return _FLAG_CODES[field].get(str(value).strip().upper(), "")


def normalize_two_b_source_flags(frame: pd.DataFrame) -> None:
    isd = frame.get("source", pd.Series("", index=frame.index)).isin({"ISD", "ISDA"})
    for field, aliases in {
        "reverse_charge": ("rev", "rchrg", "reverse_charge"),
        "itc_available": ("itcavl", "itc_avl", "itc_available", "itcelg"),
    }.items():
        columns = [column for column in frame if column != field and column.rsplit(".", 1)[-1] in aliases]
        is_reverse_charge = field == "reverse_charge"
        if field not in frame and not columns and not (is_reverse_charge and isd.any()):
            continue
        values = frame.get(field, pd.Series("", index=frame.index)).fillna("").astype(str).str.strip()
        for column in columns:
            values = values.mask(values.eq(""), frame.pop(column).fillna("").astype(str).str.strip())
        if is_reverse_charge:
            values = values.mask(values.eq("") & isd, "N")
        frame[field] = values.map(lambda value: recognized_flag(value, field) or value)


def two_b_flagged_tax(source: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    rcm = source.get("reverse_charge", pd.Series("", index=source.index))
    itc = source.get("itc_available", pd.Series("", index=source.index))
    classified = rcm.eq("Y") | (rcm.eq("N") & itc.isin({"Y", "N"}))
    heads = source.reindex(columns=list(TWO_B_TAX_COLUMNS)).apply(pd.to_numeric, errors="coerce")
    row_tax = heads.sum(axis=1).round(2)
    return row_tax.loc[rcm.eq("N") & itc.eq("Y")], row_tax.loc[~classified & row_tax.ne(0)]


def unclassified_tax_warning(source: pd.DataFrame) -> str | None:
    _, unclassified = two_b_flagged_tax(source)
    if unclassified.empty:
        return None
    count = len(unclassified)
    return (
        f"GSTR-2B tax is unclassified for {count} {'row' if count == 1 else 'rows'} "
        f"(signed total ₹{round2(unclassified.sum()):,.2f}). Source ITC or reverse-charge flags are missing or unknown."
    )
