from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional

import pandas as pd

from .shared import (
    RecoResult,
    STATUS_EXACT_MATCH,
    STATUS_FUZZY,
    STATUS_MINOR_MISMATCH,
    STATUS_MISMATCH,
    _amounts_key,
    _best_candidate_index,
    _exact_match,
    _filter_candidates_by_date,
    _filter_candidates_by_invoice,
    _fuzzy_ratio,
    _load_2b_conso_via_export,
    _load_purchase_register_xlsx,
    _normalize_gstin,
    _normalize_invoice_no_step2,
    _normalize_pr_df,
    _round2,
    _to_text,
)
from .workbook import finalize_purchase_reco_output

def reconcile_2b_with_purchase_register(
    *,
    base_dir: Path,
    gstin_folder: str,
    periods: List[str],
    purchase_register_xlsx: Optional[Path] = None,
    purchase_register_df: Optional[pd.DataFrame] = None,
    out_dir: Optional[Path] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
    fuzzy_threshold: float = 0.90,
    match_tolerance: float = 0.05,
    taxable_tolerance: float = 5.0,
    date_tolerance_days: int = 0,
    strip_leading_zeros: bool = False,
    allow_suffix_match: bool = False,
    party_name_source: str = "mixed",
    match_supplier_name_source: str = "as_is",
    mismatch_supplier_name_source: str = "books",
    hide_cess_when_all_zero: bool = False,
    hide_igst_when_all_zero: bool = False,
    summary_match_value_source: str = "2b",
    summary_tolerable_value_source: str = "least",
    summary_intolerable_value_source: str = "least",
    summary_mismatch_value_source: str = "least",
    source_mode: str = "ask",
    allow_missing_periods: bool = False,
) -> RecoResult:
    def _report(msg: str):
        if progress_callback:
            progress_callback(msg)

    match_tolerance = max(0.0, float(match_tolerance or 0.0))
    taxable_tolerance = max(0.0, float(taxable_tolerance or 0.0))
    date_tolerance_days = max(0, int(date_tolerance_days or 0))
    strip_leading_zeros = bool(strip_leading_zeros)
    allow_suffix_match = bool(allow_suffix_match)
    party_name_source = str(party_name_source or "mixed").strip().lower()
    if party_name_source == "books":
        match_supplier_name_source = "books"
        mismatch_supplier_name_source = "books"
    elif party_name_source == "2b":
        match_supplier_name_source = "2b"
        mismatch_supplier_name_source = "2b"
    elif party_name_source == "mixed":
        match_supplier_name_source = "as_is"
        mismatch_supplier_name_source = "books"

    match_supplier_name_source = str(match_supplier_name_source or "as_is").strip().lower()
    if match_supplier_name_source not in {"as_is", "books", "2b"}:
        match_supplier_name_source = "as_is"
    mismatch_supplier_name_source = str(mismatch_supplier_name_source or "books").strip().lower()
    if mismatch_supplier_name_source not in {"books", "2b"}:
        mismatch_supplier_name_source = "books"

    def _norm_summary_source(v: object, fallback: str) -> str:
        s = str(v or fallback).strip().lower()
        if s not in {"2b", "books", "least"}:
            return fallback
        return s

    summary_match_value_source = _norm_summary_source(summary_match_value_source, "2b")
    summary_tolerable_value_source = _norm_summary_source(summary_tolerable_value_source, "least")
    summary_intolerable_value_source = _norm_summary_source(summary_intolerable_value_source, "least")
    summary_mismatch_value_source = _norm_summary_source(summary_mismatch_value_source, "least")

    _report("2B Purchase Reco: Reading purchase register...")
    if purchase_register_df is not None:
        pr_df = _normalize_pr_df(purchase_register_df)
    elif purchase_register_xlsx is not None:
        pr_df = _load_purchase_register_xlsx(purchase_register_xlsx)
    else:
        raise ValueError("Purchase register: provide purchase_register_xlsx or purchase_register_df")

    _report("2B Purchase Reco: Preparing 2B conso (all doc types)...")
    b2_df, source_desc = _load_2b_conso_via_export(
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        periods=periods,
        progress_callback=progress_callback,
        source_mode=source_mode,
        allow_missing_periods=allow_missing_periods,
    )

    if pr_df.empty:
        raise ValueError("Purchase Register: No rows found")
    if b2_df.empty:
        raise ValueError("2B_Conso: No rows found")

    if strip_leading_zeros:
        pr_df = pr_df.copy()
        b2_df = b2_df.copy()
        pr_df["_inv_norm_loose"] = pr_df["Invoice number"].apply(lambda v: _normalize_invoice_no_step2(v, strip_leading_zeros=True))
        b2_df["_inv_norm_loose"] = b2_df["Invoice number"].apply(lambda v: _normalize_invoice_no_step2(v, strip_leading_zeros=True))
    else:
        pr_df["_inv_norm_loose"] = pr_df["_inv_norm"]
        b2_df["_inv_norm_loose"] = b2_df["_inv_norm"]

    _report(
        f"2B Purchase Reco: Matching | purchase_rows={len(pr_df)} | 2b_rows={len(b2_df)} | "
        f"source={source_desc} | tolerance={match_tolerance:.2f} | taxable_tol={taxable_tolerance:.2f} | date_tol={date_tolerance_days}"
    )

    unmatched_pr = set(pr_df.index.tolist())
    unmatched_b2 = set(b2_df.index.tolist())

    matches: List[Dict[str, object]] = []
    counts_by_step: Dict[str, int] = {}

    def _apply_step(
        step_name: str,
        *,
        match_gstin: bool,
        normalize_inv: bool,
        taxable_tol: float,
        fuzzy: bool = False,
        date_tol: int = 0,
        invoice_field: str = "_inv_norm",
        allow_suffix: bool = False,
    ):
        nonlocal matches

        step_count = 0
        pr_indices = [i for i in pr_df.index.tolist() if i in unmatched_pr]
        b2_work = b2_df.loc[list(unmatched_b2)] if unmatched_b2 else b2_df.iloc[0:0]

        for pri in pr_indices:
            pr_row = pr_df.loc[pri]

            if not fuzzy:
                # Fast filter by date and invoice no key.
                pr_date = pr_row.get("Invoice Date")
                if not isinstance(pr_date, date):
                    continue

                inv_key = pr_row.get(invoice_field) if normalize_inv else pr_row.get("Invoice number")
                inv_key = _to_text(inv_key).strip()
                if not inv_key:
                    continue

                cand = b2_work
                cand = _filter_candidates_by_date(cand, pr_date, tolerance_days=date_tol)
                cand = _filter_candidates_by_invoice(
                    cand,
                    inv_key,
                    normalize_inv=normalize_inv,
                    invoice_field=invoice_field,
                    allow_suffix_match=allow_suffix,
                )

                if match_gstin:
                    cand = cand[cand["Supplier GSTIN"].astype(str).str.upper() == _normalize_gstin(pr_row.get("Supplier GSTIN"))]

                if cand.empty:
                    continue

                # Apply exact amounts check.
                mask = cand.apply(
                    lambda r: _exact_match(
                        pr_row,
                        r,
                        match_gstin=match_gstin,
                        normalize_inv=normalize_inv,
                        taxable_tol=taxable_tol,
                        match_tolerance=match_tolerance,
                        date_tolerance_days=date_tol,
                        invoice_field=invoice_field,
                        allow_suffix_match=allow_suffix,
                    ),
                    axis=1,
                )
                cand2 = cand[mask]
                if cand2.empty:
                    continue

                chosen_idx = _best_candidate_index(pr_row, cand2, prefer_gstin=True)
                if chosen_idx is None:
                    continue

                b2_row = b2_df.loc[chosen_idx]
                unmatched_pr.discard(pri)
                unmatched_b2.discard(chosen_idx)

                step_count += 1
                matches.append(
                    {
                        "_pr_index": pri,
                        "_2b_index": chosen_idx,
                        "match_step": step_name,
                        "match_score": None,
                        "conso_source": source_desc,
                    }
                )

                # Refresh b2_work view for the remaining candidates (keeps performance sane)
                if unmatched_b2:
                    b2_work = b2_df.loc[list(unmatched_b2)]
                else:
                    b2_work = b2_df.iloc[0:0]

            else:
                # Step 6: fuzzy on combined key string.
                pr_date = pr_row.get("Invoice Date")
                if not isinstance(pr_date, date):
                    continue

                pr_key = _build_fuzzy_key(pr_row, normalize_inv=True, invoice_field=invoice_field)
                if not pr_key:
                    continue

                cand = b2_work
                # Keep it sane: require date + exact amounts, fuzzy only decides among invoice/gstin variations.
                cand = _filter_candidates_by_date(cand, pr_date, tolerance_days=date_tol)
                if cand.empty:
                    continue

                pr_taxable, pr_igst, pr_cgst, pr_sgst, pr_cess = _amounts_key(pr_row)
                cand = cand[
                    (cand["IGST"].apply(_round2) - pr_igst).abs() <= match_tolerance
                ]
                cand = cand[
                    (cand["CGST"].apply(_round2) - pr_cgst).abs() <= match_tolerance
                ]
                cand = cand[
                    (cand["SGST"].apply(_round2) - pr_sgst).abs() <= match_tolerance
                ]
                cand = cand[
                    (cand["Cess"].apply(_round2) - pr_cess).abs() <= match_tolerance
                ]
                # Allow the same taxable tolerance as step 3 (beta friendliness).
                cand = cand[
                    (cand["Taxable value"].apply(_round2) - pr_taxable).abs()
                    <= max(0.0, float(taxable_tol or 0.0))
                ]

                if cand.empty:
                    continue

                best_score = -1.0
                best_idx: Optional[int] = None
                for idx, b2_row in cand.iterrows():
                    b2_key = _build_fuzzy_key(b2_row, normalize_inv=True, invoice_field=invoice_field)
                    score = _fuzzy_ratio(pr_key, b2_key)
                    if score > best_score:
                        best_score = score
                        if isinstance(idx, int):
                            best_idx = idx
                        else:
                            try:
                                best_idx = int(idx)  # type: ignore[arg-type]
                            except Exception:
                                best_idx = int(str(idx))

                if best_idx is None or best_score < float(fuzzy_threshold or 0.0):
                    continue

                unmatched_pr.discard(pri)
                unmatched_b2.discard(best_idx)

                step_count += 1
                matches.append(
                    {
                        "_pr_index": pri,
                        "_2b_index": best_idx,
                        "match_step": step_name,
                        "match_score": float(best_score),
                        "conso_source": source_desc,
                    }
                )

                if unmatched_b2:
                    b2_work = b2_df.loc[list(unmatched_b2)]
                else:
                    b2_work = b2_df.iloc[0:0]

        counts_by_step[step_name] = step_count

    def _build_fuzzy_key(row: pd.Series, *, normalize_inv: bool, invoice_field: str = "_inv_norm") -> str:
        gstin = _normalize_gstin(row.get("Supplier GSTIN"))
        inv = row.get(invoice_field) if normalize_inv else row.get("Invoice number")
        inv = _to_text(inv).strip().upper()
        dt = row.get("Invoice Date")
        dt_txt = dt.isoformat() if isinstance(dt, date) else ""
        taxable, igst, cgst, sgst, cess = _amounts_key(row)
        return f"{gstin}|{inv}|{dt_txt}|{taxable:.2f}|{igst:.2f}|{cgst:.2f}|{sgst:.2f}|{cess:.2f}"

    # Cascade steps (greedy consume)
    _apply_step("1_exact", match_gstin=True, normalize_inv=False, taxable_tol=0.0)
    _apply_step("2_norm_inv", match_gstin=True, normalize_inv=True, taxable_tol=0.0)
    _apply_step("3_taxable_tol", match_gstin=True, normalize_inv=True, taxable_tol=taxable_tolerance)
    if date_tolerance_days > 0:
        _apply_step("4_date_tol", match_gstin=True, normalize_inv=True, taxable_tol=0.0, date_tol=date_tolerance_days)
        _apply_step("5_date_tol_taxable", match_gstin=True, normalize_inv=True, taxable_tol=taxable_tolerance, date_tol=date_tolerance_days)
    if strip_leading_zeros:
        _apply_step("6_loose_inv", match_gstin=True, normalize_inv=True, taxable_tol=taxable_tolerance, date_tol=date_tolerance_days, invoice_field="_inv_norm_loose")
    if allow_suffix_match:
        _apply_step("7_suffix_inv", match_gstin=True, normalize_inv=True, taxable_tol=taxable_tolerance, date_tol=date_tolerance_days, invoice_field="_inv_norm_loose", allow_suffix=True)
    _apply_step("GSTIN_mismatch", match_gstin=False, normalize_inv=False, taxable_tol=0.0)
    _apply_step("GSTIN_mismatch_norm_inv", match_gstin=False, normalize_inv=True, taxable_tol=0.0)
    _apply_step("9_fuzzy", match_gstin=False, normalize_inv=True, taxable_tol=taxable_tolerance, fuzzy=True, date_tol=date_tolerance_days, invoice_field="_inv_norm_loose")

    total_matched = int(len(matches))

    def _fmt_date(d: object) -> str:
        return d.strftime("%d-%m-%Y") if isinstance(d, date) else ""

    def _status_for_match(row: Dict[str, object], pr_row: pd.Series, b2_row: pd.Series) -> str:
        step = str(row.get("match_step") or "")
        if step == "9_fuzzy":
            return STATUS_FUZZY

        if step in ("GSTIN_mismatch", "GSTIN_mismatch_norm_inv"):
            return STATUS_MISMATCH

        # Minor mismatch: tax values differ but still within configured tolerance.
        tax_diffs = (
            abs(_round2(pr_row.get("IGST")) - _round2(b2_row.get("IGST"))),
            abs(_round2(pr_row.get("CGST")) - _round2(b2_row.get("CGST"))),
            abs(_round2(pr_row.get("SGST")) - _round2(b2_row.get("SGST"))),
            abs(_round2(pr_row.get("Cess")) - _round2(b2_row.get("Cess"))),
        )
        if any(0.0 < float(d) <= match_tolerance for d in tax_diffs):
            return STATUS_MINOR_MISMATCH

        return STATUS_EXACT_MATCH

    def _note_for_match(
        row: Dict[str, object],
        pr_row: pd.Series,
        b2_row: pd.Series,
        status: str,
    ) -> str:
        # This column is intentionally editable by the user, while the canonical
        # 'Status' stays stable for grouping/slicers.
        if status == STATUS_EXACT_MATCH:
            step = str(row.get("match_step") or "")
            if "date_tol" in step:
                return "inv. dt within tolerance"
            if step == "6_loose_inv":
                return "inv. no normalized (leading zeros)"
            if step == "7_suffix_inv":
                return "inv. no matched by suffix"
            diffs = (
                _round2(pr_row.get("Taxable value")) - _round2(b2_row.get("Taxable value")),
                _round2(pr_row.get("IGST")) - _round2(b2_row.get("IGST")),
                _round2(pr_row.get("CGST")) - _round2(b2_row.get("CGST")),
                _round2(pr_row.get("SGST")) - _round2(b2_row.get("SGST")),
                _round2(pr_row.get("Cess")) - _round2(b2_row.get("Cess")),
            )
            if any(abs(float(x)) > 0.0 for x in diffs):
                return "within tolerance"
            return ""
        if status == STATUS_MINOR_MISMATCH:
            return "within tolerance"
        if status != STATUS_FUZZY:
            return status

        fields: List[str] = []
        if _normalize_gstin(pr_row.get("Supplier GSTIN")) != _normalize_gstin(b2_row.get("Supplier GSTIN")):
            fields.append("gstin")

        inv1 = _normalize_invoice_no_step2(pr_row.get("Invoice number"))
        inv2 = _normalize_invoice_no_step2(b2_row.get("Invoice number"))
        if inv1.strip().upper() != inv2.strip().upper():
            fields.append("inv. no")

        d1 = pr_row.get("Invoice Date")
        d2 = b2_row.get("Invoice Date")
        if not (isinstance(d1, date) and isinstance(d2, date) and d1 == d2):
            fields.append("inv. dt")

        taxable_diff = _round2(pr_row.get("Taxable value")) - _round2(b2_row.get("Taxable value"))
        if abs(float(taxable_diff)) > 0.0:
            fields.append("taxable")

        if not fields:
            fields = ["mismatch"]

        return f"{STATUS_FUZZY}({', '.join(fields)})"

    def _summary_source_for_status(status: str) -> str:
        if status == STATUS_EXACT_MATCH:
            return summary_match_value_source
        if status == STATUS_MINOR_MISMATCH:
            return summary_tolerable_value_source
        if status == STATUS_MISMATCH:
            return summary_intolerable_value_source
        return summary_mismatch_value_source

    def _summary_amount_for_row(row: pd.Series, field: str) -> float:
        books_v = _round2(row.get(f"Books {field}"))
        b2_v = _round2(row.get(f"2B {field}"))
        source = _summary_source_for_status(str(row.get("Status") or ""))
        if source == "books":
            return books_v
        if source == "2b":
            return b2_v
        return min(books_v, b2_v)

    def _calculate_3b_value(books_val: float, b2_val: float, source: str) -> float:
        if source == "books":
            return books_val
        if source == "2b":
            return b2_val
        return min(books_val, b2_val)


    return finalize_purchase_reco_output(
        matches=matches,
        counts_by_step=counts_by_step,
        unmatched_pr=unmatched_pr,
        unmatched_b2=unmatched_b2,
        pr_df=pr_df,
        b2_df=b2_df,
        periods=periods,
        base_dir=base_dir,
        gstin_folder=gstin_folder,
        out_dir=out_dir,
        match_supplier_name_source=match_supplier_name_source,
        hide_cess_when_all_zero=hide_cess_when_all_zero,
        hide_igst_when_all_zero=hide_igst_when_all_zero,
        status_for_match=_status_for_match,
        note_for_match=_note_for_match,
        summary_source_for_status=_summary_source_for_status,
        calculate_3b_value=_calculate_3b_value,
        report=_report,
    )
