from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple, cast

import pandas as pd

from Application.constants import MONTH_ABBR
from Application.processing.algo.v2.prologue_models import INVOICE_VALUE_PROVENANCE_COLUMN
from Application.processing.validation.two_b_vs_three_b import (
    extract_2b_all_other_itc_components_from_itcsumm as _v_extract_2b_components,
    extract_sysgen_3b_all_other_itc_breakup as _v_extract_sysgen_breakup,
    round2 as _v_round2,
)
from Application.processing.parsers.gstr2bjson import (
    GSTR2BFlattenResult,
    gstr2b_note_direction,
    prepare_gstr2b_payload,
    signed_gstr2b_amount,
)
from .shared import period_sort_key

def _format_period(period: str) -> str:
    """Convert MMYYYY to 'Mon YY' (e.g. '092025' -> 'Sep 25')."""
    mm = period[:2]
    yy = period[4:6]
    return f"{MONTH_ABBR.get(mm, mm)} {yy}"


# ---------------------------------------------------------------------------
# GSTR2B Conso (single-sheet consolidation + 3B OTH match)
# ---------------------------------------------------------------------------


def _to_float(value) -> float:
    try:
        if value is None or value == "":
            return 0.0
        if isinstance(value, str):
            value = value.replace(",", "").strip()
            if not value:
                return 0.0
        return float(value)
    except Exception:
        return 0.0


def _has_value(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


GSTR2B_SOURCE_DOCUMENT_COLUMN = "_2b_source_document"


def _flatten_dict_like_rows(obj: dict, prefix: str = "", *, entry_key: tuple[str, str, int] | None = None) -> List[dict]:
    """Flatten portal objects to dotted keys while optionally tracking physical invoices and notes."""
    scalar_part: Dict[str, object] = {}
    child_lists: List[tuple[str, List[dict]]] = []

    for key, value in obj.items():
        full_key = f"{prefix}{key}"
        if isinstance(value, dict):
            nested_rows = _flatten_dict_like_rows(value, prefix=f"{full_key}.")
            if nested_rows:
                scalar_part.update(nested_rows[0])
        elif isinstance(value, list):
            if value and all(isinstance(item, dict) for item in value):
                child_lists.append((key, value))
            elif value:
                scalar_part[full_key] = json.dumps(value, ensure_ascii=False)
        else:
            scalar_part[full_key] = value

    if not child_lists:
        return [scalar_part]

    out: List[dict] = []
    for list_key, items in child_lists:
        for index, item in enumerate(items):
            for nested in _flatten_dict_like_rows(item, prefix=f"{prefix}{list_key}."):
                merged = dict(scalar_part)
                merged.update(nested)
                merged[f"{prefix}__line_group"] = list_key
                if entry_key is not None and list_key in {"inv", "nt"}:
                    merged[GSTR2B_SOURCE_DOCUMENT_COLUMN] = (*entry_key, list_key, index)
                out.append(merged)
    return out


def _pick_value(record: Dict[str, object], candidates: List[str]):
    cand = [c.lower() for c in candidates]
    for key, value in record.items():
        if not _has_value(value):
            continue
        lk = key.lower()
        for c in cand:
            if lk == c or lk.endswith(f".{c}"):
                return value
    return None


def _normalize_conso_row(section_name: str, period: str, raw: Dict[str, object]) -> Dict[str, object]:
    supplier_gstin = _pick_value(raw, ["ctin", "supplier_gstin", "gstin"])
    supplier_name = _pick_value(raw, ["trdnm", "trade_name", "supplier_name", "name"])
    invoice_no = _pick_value(raw, ["inum", "ntnum", "docnum", "boenum"]) or _pick_value(raw, ["oinum"])
    original_document_no = _pick_value(raw, ["oinum", "ontnum", "odocnum"])
    doc_type = _pick_value(raw, ["typ", "ntty", "note_type", "doctype", "doc_type", "doctyp", "isd_docty", "__line_group"])
    invoice_date = _pick_value(raw, ["dt", "idt", "nt_dt", "boedt", "odt", "docdt", "invdt"])
    original_document_date = _pick_value(raw, ["oidt", "ontdt", "odocdt"])

    sign = gstr2b_note_direction(section_name, doc_type)

    taxable = signed_gstr2b_amount(_to_float(_pick_value(raw, ["txval", "taxable_value"])), sign)
    igst = signed_gstr2b_amount(_to_float(_pick_value(raw, ["igst", "iamt"])), sign)
    cgst = signed_gstr2b_amount(_to_float(_pick_value(raw, ["cgst", "camt"])), sign)
    sgst = signed_gstr2b_amount(_to_float(_pick_value(raw, ["sgst", "samt"])), sign)
    cess = signed_gstr2b_amount(_to_float(_pick_value(raw, ["cess", "csamt"])), sign)
    inv_source = _pick_value(raw, ["val", "invoice_value", "ntval", "note_value"])

    row: Dict[str, object] = {
        "Period": period,
        "source": (section_name or "").upper(),
        "Supplier GSTIN": supplier_gstin or "",
        "Supplier name": supplier_name or "",
        "Invoice number": invoice_no or "",
        "Document type": doc_type or "",
        "Invoice Date": invoice_date or "",
        "Original document number": original_document_no or "",
        "Original document date": original_document_date or "",
        "Taxable value": taxable,
        "IGST": igst,
        "CGST": cgst,
        "SGST": sgst,
        "Cess": cess,
        "Invoice Value": signed_gstr2b_amount(_to_float(inv_source), sign),
        INVOICE_VALUE_PROVENANCE_COLUMN: "supplied" if inv_source is not None else "absent",
    }

    consumed_suffixes = {
        "ctin", "supplier_gstin", "gstin",
        "trdnm", "trade_name", "supplier_name", "name",
        "inum", "oinum", "ntnum", "docnum", "boenum",
        "typ", "ntty", "note_type", "doctype", "doc_type", "doctyp", "__line_group",
        "dt", "idt", "nt_dt", "boedt", "odt", "docdt", "invdt",
        "txval", "taxable_value",
        "igst", "iamt", "cgst", "camt", "sgst", "samt", "cess", "csamt",
        "val", "invoice_value", "ntval", "note_value",
    }

    for key, value in raw.items():
        if not _has_value(value):
            continue
        suffix = key.split(".")[-1].lower()
        if suffix in consumed_suffixes:
            continue
        row[key] = value

    return row


def _flatten_gstr2b_conso_rows_prepared(data: dict, period: str, *, preserve_document_identity: bool) -> List[dict]:
    docdata = data.get("data", {}).get("docdata", {})
    rows: List[dict] = []

    for section_name, entries in docdata.items():
        for index, entry in enumerate(entries):
            entry_key = (period, section_name, index) if preserve_document_identity else None
            for record in _flatten_dict_like_rows(entry, entry_key=entry_key):
                rows.append(_normalize_conso_row(section_name, period, record))
    return rows

def flatten_gstr2b_conso_rows_with_diagnostics(data: dict, period: str, *, preserve_document_identity: bool = False) -> GSTR2BFlattenResult:
    """Flatten only supported, numerically valid 2B records for Conso."""
    prepared = prepare_gstr2b_payload(data)
    return GSTR2BFlattenResult(
        rows=_flatten_gstr2b_conso_rows_prepared(prepared.payload, period, preserve_document_identity=preserve_document_identity),
        diagnostics=prepared.diagnostics,
    )


def _flatten_gstr2b_conso_rows(data: dict, period: str) -> List[dict]:
    """Compatibility wrapper for callers that only need Conso rows."""
    return flatten_gstr2b_conso_rows_with_diagnostics(data, period).rows



def _extract_2b_oth_totals_from_itcsumm(data: dict) -> Optional[Dict[str, float]]:
    """Backward-compatible wrapper: now implemented in Application.gstr2bvalidator."""
    comp = _v_extract_2b_components(data)
    if comp is None:
        return None
    return comp.net


def _round2(value: float) -> float:
    """Round to 2 decimals using half-up rounding (portal style)."""
    return _v_round2(float(value))


def _extract_2b_all_other_itc_components_from_itcsumm(data: dict):
    """Backward-compatible wrapper: now implemented in Application.gstr2bvalidator."""
    return _v_extract_2b_components(data)


def _compute_2b_b2b_breakdowns(raw_2b: dict, period: str) -> Dict[str, float]:
    """Compute small diagnostic breakdowns from 2B docdata.b2b.

    These do NOT replace the official OTH mapping; they exist to help explain
    mismatches vs SysGen 3B by showing where 2B amounts live.

    Returns flat numeric columns (missing data -> 0.0).
    """
    mm = str(period or "")[:2]
    out = {
        "2B_B2B_blank_IGST": 0.0,
        "2B_B2B_blank_CGST": 0.0,
        "2B_B2B_blank_SGST": 0.0,
        "2B_B2B_blank_Cess": 0.0,
        "2B_B2B_einv_IGST": 0.0,
        "2B_B2B_einv_CGST": 0.0,
        "2B_B2B_einv_SGST": 0.0,
        "2B_B2B_einv_Cess": 0.0,
        "2B_B2B_dt_in_month_IGST": 0.0,
        "2B_B2B_dt_in_month_CGST": 0.0,
        "2B_B2B_dt_in_month_SGST": 0.0,
        "2B_B2B_dt_in_month_Cess": 0.0,
        "2B_B2B_dt_other_month_IGST": 0.0,
        "2B_B2B_dt_other_month_CGST": 0.0,
        "2B_B2B_dt_other_month_SGST": 0.0,
        "2B_B2B_dt_other_month_Cess": 0.0,
    }

    docdata = raw_2b.get("data", {}).get("docdata", {})
    suppliers = docdata.get("b2b", [])
    if not isinstance(suppliers, list):
        return out

    for sup in suppliers:
        if not isinstance(sup, dict):
            continue
        invs = sup.get("inv", [])
        if not isinstance(invs, list):
            continue
        for inv in invs:
            if not isinstance(inv, dict):
                continue

            igst = _to_float(inv.get("igst") or inv.get("iamt"))
            cgst = _to_float(inv.get("cgst") or inv.get("camt"))
            sgst = _to_float(inv.get("sgst") or inv.get("samt"))
            cess = _to_float(inv.get("cess") or inv.get("csamt"))

            srctyp = str(inv.get("srctyp") or "").strip().upper()
            if srctyp == "E-INVOICE":
                out["2B_B2B_einv_IGST"] += igst
                out["2B_B2B_einv_CGST"] += cgst
                out["2B_B2B_einv_SGST"] += sgst
                out["2B_B2B_einv_Cess"] += cess
            else:
                out["2B_B2B_blank_IGST"] += igst
                out["2B_B2B_blank_CGST"] += cgst
                out["2B_B2B_blank_SGST"] += sgst
                out["2B_B2B_blank_Cess"] += cess

            dt = str(inv.get("dt") or "").strip()
            inv_mm = dt[3:5] if len(dt) >= 5 else ""
            if inv_mm and mm and inv_mm == mm:
                out["2B_B2B_dt_in_month_IGST"] += igst
                out["2B_B2B_dt_in_month_CGST"] += cgst
                out["2B_B2B_dt_in_month_SGST"] += sgst
                out["2B_B2B_dt_in_month_Cess"] += cess
            else:
                out["2B_B2B_dt_other_month_IGST"] += igst
                out["2B_B2B_dt_other_month_CGST"] += cgst
                out["2B_B2B_dt_other_month_SGST"] += sgst
                out["2B_B2B_dt_other_month_Cess"] += cess

    return out


def _is_2b_validation_eligible_row(row: Dict[str, object]) -> bool:
    """Return True when a conso row should contribute to 2B validation totals."""
    src = str(row.get("source", "")).strip().upper()
    if not src:
        return False

    # Validation compares against non-reverse eligible ITC only.
    if any(token in src for token in ("IMPG", "IMPS", "ISD")):
        return False

    itc_flag = _pick_value(row, ["itcavl", "itc_available", "itc_avl"])
    itc_norm = str(itc_flag or "").strip().upper()
    if itc_norm in {"N", "NO", "NOT AVAILABLE", "INELIGIBLE", "0"}:
        return False
    if itc_norm and itc_norm not in {"Y", "YES", "AVAILABLE", "ELIGIBLE", "A"}:
        return False

    rev_flag = _pick_value(row, ["rev", "inv.rev", "rchrg"])
    if str(rev_flag or "").strip().upper() == "Y":
        return False

    return True


def _validation_amounts(row: Dict[str, object]) -> Dict[str, float]:
    """Return row amounts as they should contribute to validation totals."""
    source = str(row.get("source", "")).strip().upper()
    if source in {"B2BA", "CDNRA"} and str(row.get("Amendment_Flag", "")).strip().upper() == "Y":
        return {
            "Taxable": _round2(_to_float(row.get("Amendment_Diff_Taxable"))),
            "IGST": _round2(_to_float(row.get("Amendment_Diff_IGST"))),
            "CGST": _round2(_to_float(row.get("Amendment_Diff_CGST"))),
            "SGST": _round2(_to_float(row.get("Amendment_Diff_SGST"))),
            "Cess": _round2(_to_float(row.get("Amendment_Diff_Cess"))),
        }
    return {
        "Taxable": _round2(_to_float(row.get("Taxable value"))),
        "IGST": _round2(_to_float(row.get("IGST"))),
        "CGST": _round2(_to_float(row.get("CGST"))),
        "SGST": _round2(_to_float(row.get("SGST"))),
        "Cess": _round2(_to_float(row.get("Cess"))),
    }


def _compute_2b_oth_totals(rows: List[dict]) -> Dict[str, float]:
    totals = {"IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0}
    for row in rows:
        if not _is_2b_validation_eligible_row(row):
            continue

        amounts = _validation_amounts(row)
        totals["IGST"] += amounts["IGST"]
        totals["CGST"] += amounts["CGST"]
        totals["SGST"] += amounts["SGST"]
        totals["Cess"] += amounts["Cess"]
    return totals


def _normalize_amendment_doc_key(value) -> str:
    txt = str(value or "").strip().upper()
    txt = re.sub(r"\s+", "", txt)
    return txt


def _amendment_amounts(row: Dict[str, object]) -> Dict[str, float]:
    return {
        "Taxable": _round2(_to_float(row.get("Taxable value"))),
        "IGST": _round2(_to_float(row.get("IGST"))),
        "CGST": _round2(_to_float(row.get("CGST"))),
        "SGST": _round2(_to_float(row.get("SGST"))),
        "Cess": _round2(_to_float(row.get("Cess"))),
    }


def _apply_amendment_logic_to_rows(rows: List[dict]) -> List[dict]:
    """Annotate 2B conso rows with amendment trace/differential values.

    Rule used:
    - For B2BA/CDNRA rows, find original document by (Supplier GSTIN, Invoice number)
      in all previous periods of current FY (chronological order).
    - If found, differential = current - previous (with natural +/- signs).
    - If not found, first-time receipt for recipient side; differential = current.
    """
    if not rows:
        return rows

    out: List[dict] = [dict(r) for r in rows]

    base_ledger: Dict[Tuple[str, str], Dict[str, object]] = {}
    note_ledger: Dict[Tuple[str, str], Dict[str, object]] = {}

    def _empty_tag(row: Dict[str, object]) -> None:
        row["Amendment_Flag"] = ""
        row["Amendment_Type"] = ""
        row["Amendment_Ref_Period"] = ""
        row["Amendment_Diff_Taxable"] = ""
        row["Amendment_Diff_IGST"] = ""
        row["Amendment_Diff_CGST"] = ""
        row["Amendment_Diff_SGST"] = ""
        row["Amendment_Diff_Cess"] = ""

    idx_sorted = sorted(
        range(len(out)),
        key=lambda i: (period_sort_key(str(out[i].get("Period", "") or "")), i),
    )

    for idx in idx_sorted:
        row = out[idx]
        _empty_tag(row)

        source = str(row.get("source", "") or "").strip().upper()
        period = str(row.get("Period", "") or "").strip()
        gstin = str(row.get("Supplier GSTIN", "") or "").strip().upper()
        doc_no = _normalize_amendment_doc_key(row.get("Invoice number"))

        if not gstin or not doc_no:
            continue

        key = (gstin, doc_no)
        curr = _amendment_amounts(row)

        if source == "B2BA":
            prev = base_ledger.get(key)
            row["Amendment_Flag"] = "Y"
            if prev:
                prev_amt = cast(Dict[str, float], prev.get("amounts") or {})
                row["Amendment_Type"] = "existing_original"
                row["Amendment_Ref_Period"] = str(prev.get("period") or "")
                row["Amendment_Diff_Taxable"] = _round2(curr["Taxable"] - _to_float(prev_amt.get("Taxable")))
                row["Amendment_Diff_IGST"] = _round2(curr["IGST"] - _to_float(prev_amt.get("IGST")))
                row["Amendment_Diff_CGST"] = _round2(curr["CGST"] - _to_float(prev_amt.get("CGST")))
                row["Amendment_Diff_SGST"] = _round2(curr["SGST"] - _to_float(prev_amt.get("SGST")))
                row["Amendment_Diff_Cess"] = _round2(curr["Cess"] - _to_float(prev_amt.get("Cess")))
            else:
                row["Amendment_Type"] = "first_time_for_recipient"
                row["Amendment_Ref_Period"] = ""
                row["Amendment_Diff_Taxable"] = curr["Taxable"]
                row["Amendment_Diff_IGST"] = curr["IGST"]
                row["Amendment_Diff_CGST"] = curr["CGST"]
                row["Amendment_Diff_SGST"] = curr["SGST"]
                row["Amendment_Diff_Cess"] = curr["Cess"]

            base_ledger[key] = {"period": period, "amounts": curr}
            continue

        if source == "CDNRA":
            prev = note_ledger.get(key)
            row["Amendment_Flag"] = "Y"
            if prev:
                prev_amt = cast(Dict[str, float], prev.get("amounts") or {})
                row["Amendment_Type"] = "existing_original"
                row["Amendment_Ref_Period"] = str(prev.get("period") or "")
                row["Amendment_Diff_Taxable"] = _round2(curr["Taxable"] - _to_float(prev_amt.get("Taxable")))
                row["Amendment_Diff_IGST"] = _round2(curr["IGST"] - _to_float(prev_amt.get("IGST")))
                row["Amendment_Diff_CGST"] = _round2(curr["CGST"] - _to_float(prev_amt.get("CGST")))
                row["Amendment_Diff_SGST"] = _round2(curr["SGST"] - _to_float(prev_amt.get("SGST")))
                row["Amendment_Diff_Cess"] = _round2(curr["Cess"] - _to_float(prev_amt.get("Cess")))
            else:
                row["Amendment_Type"] = "first_time_for_recipient"
                row["Amendment_Ref_Period"] = ""
                row["Amendment_Diff_Taxable"] = curr["Taxable"]
                row["Amendment_Diff_IGST"] = curr["IGST"]
                row["Amendment_Diff_CGST"] = curr["CGST"]
                row["Amendment_Diff_SGST"] = curr["SGST"]
                row["Amendment_Diff_Cess"] = curr["Cess"]

            note_ledger[key] = {"period": period, "amounts": curr}
            continue

        if source == "B2B":
            base_ledger[key] = {"period": period, "amounts": curr}
        elif source == "CDNR":
            note_ledger[key] = {"period": period, "amounts": curr}

    return out


def _extract_3b_oth_totals(data: dict) -> Dict[str, float]:
    """Return 4A5 'All other ITC' NET of 4D rule-based ineligible (ty='RUL').

    GSTR-3B ``itc_avl[ty=OTH]`` is the *gross* amount filed in 4A(5).
    ``itc_inelg[ty=RUL]`` is the rule-based reversal (4D(1)(b)) which the
    taxpayer has already reversed inside the same 3B.  Subtracting it gives
    the *net* figure that matches the GSTR-2B itcsumm.itcavl.nonrevsup total.

    ``itc_inelg[ty=OTH]`` (sec-17(5) blocked ITC) is NOT subtracted here
    because those supplier invoices appear in GSTR-2B under itcunavl, not
    itcavl, so they are already excluded from the 2B side.
    """
    out = {"IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0}
    itc_elg = data.get("summary", {}).get("data", {}).get("itc_elg", {})
    itc_avl = itc_elg.get("itc_avl", [])
    itc_inelg = itc_elg.get("itc_inelg", [])
    if not isinstance(itc_avl, list):
        return out

    for item in itc_avl:
        if not isinstance(item, dict):
            continue
        ty = str(item.get("ty", "")).upper().strip()
        if ty != "OTH":
            continue
        out["IGST"] = _to_float(item.get("iamt"))
        out["CGST"] = _to_float(item.get("camt"))
        out["SGST"] = _to_float(item.get("samt"))
        out["Cess"] = _to_float(item.get("csamt"))
        break

    # Subtract 4D(1)(b) rule-based ineligible (ty="RUL") to arrive at the
    # net figure comparable with GSTR-2B 4A(5).
    if isinstance(itc_inelg, list):
        for item in itc_inelg:
            if not isinstance(item, dict):
                continue
            if str(item.get("ty", "")).upper().strip() != "RUL":
                continue
            out["IGST"] = _round2(out["IGST"] - _to_float(item.get("iamt")))
            out["CGST"] = _round2(out["CGST"] - _to_float(item.get("camt")))
            out["SGST"] = _round2(out["SGST"] - _to_float(item.get("samt")))
            out["Cess"] = _round2(out["Cess"] - _to_float(item.get("csamt")))
            break

    return out


_MONEY_RE = re.compile(r"-?\d[\d,]*\.\d+")


def _pdf_text_lines(pdf_path: Path) -> List[str]:
    """Deprecated: moved to Application.gstr2bvalidator."""
    from Application.processing.validation.two_b_vs_three_b import pdf_text_lines

    return pdf_text_lines(pdf_path)


def _extract_sysgen_row_amounts(lines: List[str], needle: str) -> Optional[Dict[str, float]]:
    """Find a SysGen row by a needle and extract the last 4 monetary values."""
    needle_re = re.compile(needle, flags=re.IGNORECASE)
    for i, ln in enumerate(lines):
        if not needle_re.search(ln):
            continue
        window = " ".join(lines[i: i + 3])
        nums = _MONEY_RE.findall(window)
        if len(nums) < 4:
            window = " ".join(lines[max(0, i - 1): i + 6])
            nums = _MONEY_RE.findall(window)
        if len(nums) < 4:
            continue
        last4 = nums[-4:]
        igst, cgst, sgst, cess = (_round2(_to_float(v)) for v in last4)
        return {"IGST": igst, "CGST": cgst, "SGST": sgst, "Cess": cess}
    return None


def _extract_3b_all_other_itc_breakup_from_sysgen_pdf(pdf_path: Path) -> Dict[str, Optional[Dict[str, float]]]:
    """Extract SysGen 3B breakup for Table 4A5 (All other ITC) if present.

    Attempts to extract Section III Part D rows:
      - Row A (Gross)
      - Row B (Credit notes deduction)
      - Row D (Net)

    If breakup rows are not present/parseable, returns None for those rows.
    Always tries to extract the common '(5) All other ITC' line as a Net fallback.
    """
    breakup = _v_extract_sysgen_breakup(pdf_path)
    return {"row_a": breakup.row_a, "row_b": breakup.row_b, "row_d": breakup.row_d}


def _extract_3b_oth_totals_from_sysgen_pdf(pdf_path: Path) -> Dict[str, float]:
    """Extract 3B 'All other ITC' (OTH) amounts from a SysGen GSTR-3B PDF.

    Best-effort heuristic based on the SysGen PDF text containing a line like:
      "(5)  All other ITC 486.91 4,029.07 4,029.07 -150.00"

    Returns dict with keys IGST/CGST/SGST/Cess.
    Raises ValueError if extraction fails.
    """
    # Keep compatibility: return Net (row D) if possible.
    breakup = _extract_3b_all_other_itc_breakup_from_sysgen_pdf(pdf_path)
    row_d = breakup.get("row_d")
    if not row_d:
        raise ValueError("Could not parse All other ITC net values from SysGen PDF")
    return row_d



def _sum_conso_rows_by_doctype(rows: List[dict]) -> Dict[str, Dict[str, float]]:
    """Sum normalised 2B conso rows by source/doctype group.

    Returns dict keyed by source (e.g. 'B2B', 'CDNR', 'B2BA', 'CDNRA') with
    summed ``{'Taxable', 'IGST', 'CGST', 'SGST', 'Cess'}`` values.
    Only sums ITC-available rows consistent with _compute_2b_oth_totals.
    """
    totals: Dict[str, Dict[str, float]] = {}
    for row in rows:
        src = str(row.get("source", "")).strip().upper()
        if not _is_2b_validation_eligible_row(row):
            continue
        bucket = totals.setdefault(src, {"Taxable": 0.0, "IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0})
        amounts = _validation_amounts(row)
        bucket["Taxable"] += amounts["Taxable"]
        bucket["IGST"] += amounts["IGST"]
        bucket["CGST"] += amounts["CGST"]
        bucket["SGST"] += amounts["SGST"]
        bucket["Cess"] += amounts["Cess"]
    # Round all values
    for grp in totals.values():
        for k in list(grp):
            grp[k] = _round2(grp[k])
    return totals


sum_conso_rows_by_doctype = _sum_conso_rows_by_doctype
