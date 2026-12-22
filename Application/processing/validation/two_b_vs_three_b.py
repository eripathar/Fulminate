"""GSTR-2B vs SysGen GSTR-3B (4A5 All Other ITC) validation.

This module owns the 2B validation logic so it can evolve independently.

Current scope:
- Compute 2B All Other ITC (4A5) as NET = (B2B + B2BA) - (CDNR + CDNRA)
  using `data.itcsumm.itcavl`.
- Read SysGen 3B PDF net values for the same block.
- Produce rows in the UI-requested `2B_Validation` sheet format.

PDF parsing uses `pdfplumber`.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import re
from pathlib import Path
from typing import Dict, List, Optional


_MONEY_RE = re.compile(r"-?\d[\d,]*\.\d+")


def to_float(value) -> float:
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


def round2(value: float) -> float:
    """Round to 2 decimals using half-up rounding (portal style)."""
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return float(value)


def pdf_text_lines(pdf_path: Path) -> List[str]:
    """Extract PDF text as a list of non-empty stripped lines using pdfplumber."""
    try:
        head = pdf_path.read_bytes()[:16]
    except Exception as exc:
        raise ValueError(f"Unable to read SysGen file: {pdf_path}") from exc

    if not head.startswith(b"%PDF"):
        try:
            preview = pdf_path.read_text(encoding="utf-8", errors="ignore")[:300].lower()
        except Exception:
            preview = ""
        if "request rejected" in preview or "support id" in preview or "<html" in preview:
            raise ValueError(
                "Invalid SysGen PDF: file contains portal HTML/error response (Request Rejected). Re-download SysGen PDF."
            )
        raise ValueError("Invalid SysGen PDF: file is not a valid PDF. Re-download SysGen PDF.")

    try:
        import pdfplumber  # type: ignore
    except Exception as exc:
        raise ImportError("pdfplumber is required to parse PDFs") from exc

    chunks: List[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            try:
                txt = page.extract_text() or ""
            except Exception:
                txt = ""
            if txt:
                chunks.append(txt)

    text = "\n".join(chunks)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _extract_sysgen_row_amounts(lines: List[str], needle: str) -> Optional[Dict[str, float]]:
    """Find a SysGen row by a needle and extract the last 4 monetary values."""
    needle_re = re.compile(needle, flags=re.IGNORECASE)
    for i, ln in enumerate(lines):
        if not needle_re.search(ln):
            continue
        window = " ".join(lines[i : i + 3])
        nums = _MONEY_RE.findall(window)
        if len(nums) < 4:
            window = " ".join(lines[max(0, i - 1) : i + 6])
            nums = _MONEY_RE.findall(window)
        if len(nums) < 4:
            continue
        last4 = nums[-4:]
        igst, cgst, sgst, cess = (round2(to_float(v)) for v in last4)
        return {"IGST": igst, "CGST": cgst, "SGST": sgst, "Cess": cess}
    return None


@dataclass(frozen=True)
class TwoBComponents:
    b2b: Dict[str, float]
    b2ba: Dict[str, float]
    cdnr: Dict[str, float]
    cdnra: Dict[str, float]
    net: Dict[str, float]


def extract_2b_all_other_itc_components_from_itcsumm(payload: dict) -> Optional[TwoBComponents]:
    """Extract 2B components for All Other ITC (4A5) from `data.itcsumm.itcavl`."""
    itcavl = payload.get("data", {}).get("itcsumm", {}).get("itcavl", {})
    if not isinstance(itcavl, dict):
        return None

    nonrevsup = itcavl.get("nonrevsup")
    if not isinstance(nonrevsup, dict):
        return None

    othersup = itcavl.get("othersup")
    if not isinstance(othersup, dict):
        othersup = {}

    def node_amounts(node: object) -> Dict[str, float]:
        if not isinstance(node, dict):
            node = {}
        return {
            "Taxable": round2(to_float(node.get("txval"))),
            "IGST": round2(to_float(node.get("igst"))),
            "CGST": round2(to_float(node.get("cgst"))),
            "SGST": round2(to_float(node.get("sgst"))),
            "Cess": round2(to_float(node.get("cess"))),
        }

    b2b = node_amounts(nonrevsup.get("b2b"))
    b2ba = node_amounts(nonrevsup.get("b2ba"))
    cdnr = node_amounts(othersup.get("cdnr"))
    cdnra = node_amounts(othersup.get("cdnra"))

    # If detailed blocks are absent but rolled-up totals exist, use rolled-up as b2b.
    if (b2b["IGST"], b2b["CGST"], b2b["SGST"], b2b["Cess"]) == (0.0, 0.0, 0.0, 0.0):
        if any(k in nonrevsup for k in ("igst", "cgst", "sgst", "cess")):
            b2b = {
                "Taxable": round2(to_float(nonrevsup.get("txval"))),
                "IGST": round2(to_float(nonrevsup.get("igst"))),
                "CGST": round2(to_float(nonrevsup.get("cgst"))),
                "SGST": round2(to_float(nonrevsup.get("sgst"))),
                "Cess": round2(to_float(nonrevsup.get("cess"))),
            }
        else:
            return None

    # Prefer rolled non-reverse-supply totals (includes IMS debit-note effects)
    # and then net-off credit notes from othersup (4A(5) treatment).
    nonrev_total = {
        "IGST": round2(to_float(nonrevsup.get("igst"))),
        "CGST": round2(to_float(nonrevsup.get("cgst"))),
        "SGST": round2(to_float(nonrevsup.get("sgst"))),
        "Cess": round2(to_float(nonrevsup.get("cess"))),
    }
    has_nonrev_total = any(abs(nonrev_total[k]) > 0.0 for k in ("IGST", "CGST", "SGST", "Cess"))

    base_for_net = nonrev_total if has_nonrev_total else {
        "IGST": round2(b2b["IGST"] + b2ba["IGST"]),
        "CGST": round2(b2b["CGST"] + b2ba["CGST"]),
        "SGST": round2(b2b["SGST"] + b2ba["SGST"]),
        "Cess": round2(b2b["Cess"] + b2ba["Cess"]),
    }

    net = {
        "IGST": round2(base_for_net["IGST"] - (cdnr["IGST"] + cdnra["IGST"])),
        "CGST": round2(base_for_net["CGST"] - (cdnr["CGST"] + cdnra["CGST"])),
        "SGST": round2(base_for_net["SGST"] - (cdnr["SGST"] + cdnra["SGST"])),
        "Cess": round2(base_for_net["Cess"] - (cdnr["Cess"] + cdnra["Cess"])),
    }

    return TwoBComponents(b2b=b2b, b2ba=b2ba, cdnr=cdnr, cdnra=cdnra, net=net)


def extract_b2ba_supplier_summaries(payload: dict) -> Optional[Dict[str, Dict[str, float]]]:
    """Return portal B2BA supplier summaries, or None when that source block is absent."""
    cpsumm = payload.get("data", {}).get("cpsumm")
    if not isinstance(cpsumm, dict) or not isinstance(cpsumm.get("b2ba"), list):
        return None
    summaries: Dict[str, Dict[str, float]] = {}
    for item in cpsumm["b2ba"]:
        if not isinstance(item, dict):
            continue
        supplier = str(item.get("ctin") or "").strip().upper()
        if not supplier:
            continue
        current = summaries.setdefault(supplier, {"IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0})
        for tax, key in (("IGST", "igst"), ("CGST", "cgst"), ("SGST", "sgst"), ("Cess", "cess")):
            current[tax] = round2(current[tax] + to_float(item.get(key)))
    return summaries


@dataclass(frozen=True)
class Sysgen3BBreakup:
    row_a: Optional[Dict[str, float]]
    row_b: Optional[Dict[str, float]]
    row_d: Optional[Dict[str, float]]


def extract_sysgen_3b_all_other_itc_breakup(pdf_path: Path) -> Sysgen3BBreakup:
    """Return the printed 4A(5) figures through the shared SysGen parser."""
    from Application.processing.parsers.gstr3bpdf import extract_sysgen_breakup

    breakup = extract_sysgen_breakup(pdf_path)
    return Sysgen3BBreakup(breakup.row_a, breakup.row_b, breakup.row_d)


def _three_b_row_label(source: str) -> str:
    """Choose the 'particulars' label for the 3B row based on data source."""
    src = str(source or "").strip().lower()
    if src == "missing":
        return "Not validated (3B SysGen not available)"
    if src == "sysgen_pdf_parse_error":
        return "Not validated (3B SysGen 4A(5) net row unavailable)"
    if src == "sysgen_preparation_required":
        return "Not validated (3B SysGen preparation required)"
    if src == "sysgen_identity_mismatch":
        return "Not validated (3B SysGen identity mismatch)"
    if src == "error":
        return "Not validated (3B source error)"
    return "Not validated (3B SysGen figures unavailable)"


def build_validation_rows(
    period: str,
    two_b: Optional[TwoBComponents],
    three_b_net: Dict[str, float],
    three_b_source: str,
    *,
    two_b_line_totals: Optional[Dict[str, Dict[str, float]]] = None,
    b2ba_supplier_differences: Optional[Dict[str, Dict[str, float]]] = None,
    b2ba_control_status: str = "",
) -> List[dict]:
    """Return rows in grid/matrix format for the 2B validation sheet.

    Each row represents a document type (B2B, CDNR, B2BA, CDNRA, Total)
    with column groups: Summary (itcsumm), Detailed (line totals),
    Sysgen GSTR 3B - 4A5, and Difference (Detailed − 3B).

    Sysgen 3B and Difference are only populated on the Total row.

    Credit note sign convention: line totals from _sum_conso_rows_by_doctype
    already have correct signs applied by _note_sign at the row level
    (credit notes → negative, debit notes → positive). No additional
    negation is applied here.
    """

    _TAXES = ("IGST", "CGST", "SGST", "Cess")

    def _zero() -> Dict[str, float]:
        return {"IGST": 0.0, "CGST": 0.0, "SGST": 0.0, "Cess": 0.0}

    def _matches(lhs: Dict[str, float], rhs: Dict[str, float], tolerance: float = 0.01) -> bool:
        return all(abs(round2(lhs.get(k, 0.0) - rhs.get(k, 0.0))) <= tolerance for k in _TAXES)

    # ── Summary data (from itcsumm) ──────────────────────────────────────────
    if two_b is None:
        s_b2b = s_cdnr = s_b2ba = s_cdnra = _zero()
        s_total = _zero()
    else:
        s_b2b   = {k: two_b.b2b.get(k, 0.0)   for k in _TAXES}
        s_cdnr  = {k: round2(-two_b.cdnr.get(k, 0.0))  for k in _TAXES}
        s_b2ba  = {k: two_b.b2ba.get(k, 0.0)  for k in _TAXES}
        s_cdnra = {k: round2(-two_b.cdnra.get(k, 0.0)) for k in _TAXES}
        s_total = {k: two_b.net.get(k, 0.0)    for k in _TAXES}

    # ── Detailed data (line-by-line totals, already correctly signed) ────────
    if two_b_line_totals is not None:
        d_b2b   = {k: two_b_line_totals.get("B2B",   {}).get(k, 0.0)   for k in _TAXES}
        d_cdnr  = {k: two_b_line_totals.get("CDNR",  {}).get(k, 0.0)  for k in _TAXES}
        d_b2ba  = {k: two_b_line_totals.get("B2BA",  {}).get(k, 0.0)  for k in _TAXES}
        d_cdnra = {k: two_b_line_totals.get("CDNRA", {}).get(k, 0.0) for k in _TAXES}
        d_total = {k: round2(d_b2b[k] + d_cdnr[k] + d_b2ba[k] + d_cdnra[k]) for k in _TAXES}
    else:
        d_b2b = d_cdnr = d_b2ba = d_cdnra = _zero()
        d_total = _zero()

    # ── Sysgen 3B (only on Total row) ────────────────────────────────────────
    three_b_ready = three_b_source in {"sysgen_pdf", "json_fallback"} and all(k in three_b_net for k in _TAXES)
    tb_net = dict(three_b_net) if three_b_ready else {}

    # ── Difference = Detailed Total − 3B Total (only on Total row) ───────────
    ready = three_b_ready and two_b_line_totals is not None
    diff_total = {k: round2(d_total[k] - tb_net[k]) for k in _TAXES} if ready else {}
    total_label = "Total" if ready else f"Total - {_three_b_row_label(three_b_source) if not three_b_ready else 'Not validated (2B details unavailable)'}"

    inconsistent_labels = set()
    if two_b is not None and two_b_line_totals is not None:
        for label, summ, det in (
            ("B2B", s_b2b, d_b2b),
            ("CDNR", s_cdnr, d_cdnr),
            ("B2BA", s_b2ba, d_b2ba),
            ("CDNRA", s_cdnra, d_cdnra),
        ):
            if not _matches(summ, det):
                inconsistent_labels.add(label)

    # ── Build rows ───────────────────────────────────────────────────────────
    _EMPTY = {k: "" for k in _TAXES}

    def _row(month: str, particulars: str,
             summ: Dict[str, float], det: Dict[str, float],
             tb: Dict, df: Dict) -> dict:
        label = particulars
        if particulars in inconsistent_labels:
            label = f"{particulars} (detail does not match 2B summary)"
        if particulars == "B2BA" and b2ba_supplier_differences:
            label = f"{label} (supplier detail does not match summary)"
        if particulars == "B2BA" and b2ba_control_status and b2ba_control_status != "OK - exclusions explained":
            label = f"{label} ({b2ba_control_status})"
        return {
            "month": month,
            "particulars": label,
            "summ_igst": summ.get("IGST", 0.0),
            "summ_cgst": summ.get("CGST", 0.0),
            "summ_sgst": summ.get("SGST", 0.0),
            "summ_cess": summ.get("Cess", 0.0),
            "det_igst": det.get("IGST", 0.0),
            "det_cgst": det.get("CGST", 0.0),
            "det_sgst": det.get("SGST", 0.0),
            "det_cess": det.get("Cess", 0.0),
            "3b_igst": tb.get("IGST", ""),
            "3b_cgst": tb.get("CGST", ""),
            "3b_sgst": tb.get("SGST", ""),
            "3b_cess": tb.get("Cess", ""),
            "diff_igst": df.get("IGST", ""),
            "diff_cgst": df.get("CGST", ""),
            "diff_sgst": df.get("SGST", ""),
            "diff_cess": df.get("Cess", ""),
            "3b_source": three_b_source,
        }

    return [
        _row(period, "B2B",   s_b2b,   d_b2b,   _EMPTY, _EMPTY),
        _row("",     "CDNR",  s_cdnr,  d_cdnr,  _EMPTY, _EMPTY),
        _row("",     "B2BA",  s_b2ba,  d_b2ba,  _EMPTY, _EMPTY),
        _row("",     "CDNRA", s_cdnra, d_cdnra, _EMPTY, _EMPTY),
        _row("",     total_label, s_total, d_total, tb_net, diff_total),
    ]



# THREADS=
# Default worker threads for month-wise export/validation (used by Application.export).
# Set to 1 to disable parallelism. If you set env var GSTR_EXPORT_THREADS, it overrides this.
THREADS = 4
