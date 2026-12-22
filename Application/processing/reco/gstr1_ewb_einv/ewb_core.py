"""Robust EWB reconciliation core shared by production and compatibility entrypoints."""

from __future__ import annotations

from dataclasses import dataclass, field
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
import re
from typing import Callable, Mapping

import pandas as pd

from Application.business_rules.gst_tax_split import (
    derive_gst_split_from_pos_and_rate,
    state_code_from_place_of_supply,
)
from Application.processing.algo.v2.prologue import (
    PROLOGUE_NOTE_COLUMN,
    RECO_ROW_ID_COLUMN,
    DatasetColumnMap,
    build_reco_dataset,
)
from Application.processing.ingestion.periods import get_fy_periods
from Application.processing.reco.shared import parse_any_date
from Application.processing.parsers.ewaybill_party_info import parse_to_gstin_info
from Application.processing.parsers.parser_ewaybill_portal import parse_ewaybill_portal
from Application.processing.reco.gstr1_ewb_einv.sources import load_gstr1
from Application.processing.reco.gstr1_ewb_einv.tn_ewb_rules import classify_tn_ewb_requirement
from Application.processing.reco.sales_gstr1.full_reco_rows import (
    build_matched_row,
    build_unmatched_row,
)
from Application.processing.reco.sales_gstr1.salesprologue import load_sales_source_dataframe


EWB_SOURCE_EWAY_PORTAL = "ewaybill_portal"
EWB_SOURCE_GST_PORTAL = "gst_portal"
PRIMARY_EWB_STATUS = "Active"
PRIMARY_EWB_SUPPLY = "Outward Supply"
PRIMARY_EWB_DOC_TYPE = "Tax Invoice"
COMPARISON_GSTR1 = "gstr1"
COMPARISON_BOOKS = "books"
ROBUST_RECOVERY_SCORE = 19.0
ROBUST_DATE_TOLERANCE_DAYS = 3
CREDIT_NOTE_SECTIONS = {"CDNR", "CDNRA", "CDNUR", "CDNURA"}
CREDIT_NOTE_EWB_MOVEMENT_DETAIL = "Credit Notes - EWB liability on who cause movement of goods"


@dataclass(frozen=True)
class EwbDemoResult:
    full_reco: pd.DataFrame
    exceptions: pd.DataFrame
    ewb_source: pd.DataFrame
    gstr1_source: pd.DataFrame
    status_summary: pd.DataFrame
    department_comparison: pd.DataFrame
    bill_of_supply_summary: pd.DataFrame
    b2c_summary: pd.DataFrame
    partywise: pd.DataFrame
    export_alias_review: pd.DataFrame = field(default_factory=pd.DataFrame)
    duplicate_review: pd.DataFrame = field(default_factory=pd.DataFrame)
    meta: dict[str, object] = field(default_factory=dict)


def run_ewb_gstr1_demo(
    *,
    ewb_source: Path,
    gstr1_source: Path,
    selected_gstin: str,
    fy: str,
    source_kind: str = EWB_SOURCE_EWAY_PORTAL,
    comparison_kind: str = COMPARISON_GSTR1,
    aggregate_split_ewb: bool = False,
    aggregate_split_gstr1: bool = True,
    algo_config: Mapping[str, object] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> EwbDemoResult:
    """Compatibility entrypoint over the production EWB runtime."""
    selected_gstin = _gstin(selected_gstin)
    if not selected_gstin:
        raise ValueError("Selected client GSTIN is required")
    _report(progress_callback, "EWB demo: Loading selected EWB source...")
    ewb_raw = _load_selected_ewb_source(Path(ewb_source), source_kind=source_kind)
    comparison_kind = str(comparison_kind or COMPARISON_GSTR1).strip().lower()
    if comparison_kind not in {COMPARISON_GSTR1, COMPARISON_BOOKS}:
        raise ValueError(f"Unknown comparison kind: {comparison_kind}")
    _report(progress_callback, f"EWB demo: Loading {'Sales Books' if comparison_kind == COMPARISON_BOOKS else 'GSTR-1'} source...")
    if comparison_kind == COMPARISON_BOOKS:
        comparison_df = _prepare_books_dataframe(load_sales_source_dataframe(Path(gstr1_source)))
    else:
        gstr1_rows = load_gstr1(Path(gstr1_source), periods=get_fy_periods(fy))
        if not gstr1_rows:
            raise ValueError("GSTR-1 is mandatory and no usable rows were found")
        comparison_df = _prepare_gstr1_dataframe(gstr1_rows, selected_gstin=selected_gstin)

    from .ewb_runtime import run_ewb_reconciliation

    return run_ewb_reconciliation(
        ewb_df=_prepare_ewb_dataframe(ewb_raw, selected_gstin=selected_gstin, fy=fy),
        comparison_df=comparison_df,
        selected_gstin=selected_gstin,
        fy=fy,
        source_kind=source_kind,
        comparison_kind=comparison_kind,
        aggregate_split_ewb=aggregate_split_ewb,
        aggregate_split_comparison=aggregate_split_gstr1,
        algo_config=algo_config,
        progress_callback=progress_callback,
    )


def _load_selected_ewb_source(source: Path, *, source_kind: str) -> list[dict[str, object]]:
    if source_kind == EWB_SOURCE_EWAY_PORTAL:
        return parse_ewaybill_portal(source)
    if source_kind == EWB_SOURCE_GST_PORTAL:
        from Application.processing.parsers.parser_ewb import parse_ewb

        return [_map_gst_portal_ewb_row(row) for row in parse_ewb(source)]
    raise ValueError(f"Unknown EWB source kind: {source_kind}")


def _map_gst_portal_ewb_row(row: dict[str, object]) -> dict[str, object]:
    return {
        "EWB No": "",
        "EWB Date": "",
        "Supply Type": "Outward Supply",
        "Doc.No": row.get("document_no", ""),
        "Doc.Date": row.get("document_date", ""),
        "Doc.Date Parsed": row.get("document_date"),
        "Doc.Type": "Tax Invoice",
        "Other Party GSTIN": row.get("recipient_gstin", ""),
        "From GSTIN": "",
        "TO GSTIN": row.get("recipient_gstin", ""),
        "status": "Active",
        "Place of Supply": row.get("place_of_supply", ""),
        "Rate": row.get("rate", 0),
        "Applicable Tax Rate %": row.get("applicable_tax_rate_pct", ""),
        "Main HSN Code": row.get("hsn_code", ""),
        "Main HSN Desc": row.get("description", ""),
        "Assessable Value": row.get("taxable_value", 0),
        "SGST Value": row.get("sgst", 0),
        "CGST Value": row.get("cgst", 0),
        "IGST Value": row.get("igst", 0),
        "CESS Value": row.get("cess", 0),
        "Total Invoice Value": row.get("document_value", 0),
        "IRN": "",
        "Source File": "",
        "Source Row": row.get("_row_id", ""),
        "GST Portal Section": row.get("section", ""),
    }


def _prepare_ewb_dataframe(rows: list[dict[str, object]], *, selected_gstin: str, fy: str) -> pd.DataFrame:
    frame = pd.DataFrame(rows).copy()
    for column in (
        "EWB No", "Supply Type", "Doc.No", "Doc.Type", "Other Party GSTIN",
        "From GSTIN", "TO GSTIN", "status", "Main HSN Code", "Main HSN Desc",
        "From GSTIN Info", "TO GSTIN Info", "IRN", "Gen.Mode", "Source File",
        "Place of Supply", "Applicable Tax Rate %",
    ):
        if column not in frame.columns:
            frame[column] = ""
        frame[column] = frame[column].fillna("").astype(str).str.strip()
    for column in ("Assessable Value", "SGST Value", "CGST Value", "IGST Value", "CESS Value", "Total Invoice Value", "Rate"):
        if column not in frame.columns:
            frame[column] = 0.0
        frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0.0).round(2)
    frame["Document Date"] = pd.to_datetime(
        frame.get("Doc.Date Parsed", frame.get("Doc.Date")),
        dayfirst=True,
        errors="coerce",
    ).dt.date
    frame["Seller GSTIN"] = frame["From GSTIN"].map(_gstin)
    frame["Buyer GSTIN"] = frame["TO GSTIN"].map(_gstin)
    frame.loc[frame["Buyer GSTIN"].isin({"", "URP"}), "Buyer GSTIN"] = "URP"
    frame["Other Party GSTIN Normalized"] = frame["Other Party GSTIN"].map(_gstin)
    party_info = frame["TO GSTIN Info"].map(parse_to_gstin_info)
    frame["Info GSTIN"] = party_info.map(lambda item: item["gstin"])
    frame["Customer Name"] = party_info.map(lambda item: item["customer_name"])
    frame["Customer Address"] = party_info.map(lambda item: item["customer_address"])
    frame["Name/Address Split Method"] = party_info.map(lambda item: item["address_start_method"])
    frame["Name/Address Split Token"] = party_info.map(lambda item: item["address_start_token"])
    frame["Period"] = frame["Document Date"].map(_period_from_date)
    frame["Place of Supply"] = frame.apply(_resolve_place_of_supply, axis=1)
    frame = _derive_missing_tax_split(frame, selected_gstin=selected_gstin)
    frame["Derived Rate"] = frame.apply(_derived_rate, axis=1)
    frame["Outside Selected FY"] = ~frame["Period"].isin(set(get_fy_periods(fy)))
    frame["Seller GSTIN Mismatch"] = frame["Seller GSTIN"].ne("") & frame["Seller GSTIN"].ne(selected_gstin)
    frame["Buyer GSTIN Disagreement"] = (
        frame["Other Party GSTIN Normalized"].ne("")
        & frame["Buyer GSTIN"].ne(frame["Other Party GSTIN Normalized"])
    )
    frame["Split Group Candidate"] = frame.duplicated(
        subset=["Buyer GSTIN", "Doc.No"],
        keep=False,
    )
    frame["Normalized Document Key"] = frame["Doc.No"].map(_invoice_key)
    frame["Duplicate Group"] = ""
    frame["Duplicate Type"] = ""
    frame["Duplicate Count"] = 1
    frame["Counted in Totals"] = "Yes"
    frame["Duplicate Excluded Value"] = 0.0
    frame["Manual Decision"] = "Pending"
    frame = _annotate_ewb_duplicates(frame)
    is_active = frame["status"].str.casefold().eq(PRIMARY_EWB_STATUS.casefold())
    is_outward_supply_tax_invoice = (
        frame["Supply Type"].str.casefold().eq(PRIMARY_EWB_SUPPLY.casefold())
        & frame["Doc.Type"].str.casefold().eq(PRIMARY_EWB_DOC_TYPE.casefold())
    )
    is_outward_export = frame["Supply Type"].str.casefold().eq("outward export")
    standard_active = is_active & (is_outward_supply_tax_invoice | is_outward_export)
    frame.loc[~standard_active & frame["Counted in Totals"].eq("Yes"), "Counted in Totals"] = "Pending Manual Decision"
    frame.loc[~is_active, "Counted in Totals"] = "No"
    frame["Primary Reco"] = standard_active & frame["Counted in Totals"].eq("Yes")
    frame["Reco Candidate"] = ~frame["Outside Selected FY"] & ~frame["Counted in Totals"].eq("Duplicate Excluded")
    frame["Department Scope"] = is_active & is_outward_supply_tax_invoice & frame["Counted in Totals"].eq("Yes")
    frame["Counted in Active Turnover"] = _economic_ewb_mask(frame)
    frame["Recipient GSTIN"] = frame["Buyer GSTIN"]
    frame["Recipient name"] = frame["Customer Name"]
    frame["Invoice number"] = frame["Doc.No"]
    frame["Reco Invoice number"] = frame["Doc.No"]
    frame["Alias Match"] = False
    frame["Alias Original Document"] = ""
    frame["Alias Basis"] = ""
    frame["Invoice Date"] = frame["Document Date"]
    frame["Invoice Value"] = frame["Total Invoice Value"]
    frame["Taxable value"] = frame["Assessable Value"]
    frame["IGST"] = frame["IGST Value"]
    frame["CGST"] = frame["CGST Value"]
    frame["SGST"] = frame["SGST Value"]
    frame["Cess"] = frame["CESS Value"]
    frame["Document type"] = frame["Doc.Type"].map(_ewb_document_type)
    frame[PROLOGUE_NOTE_COLUMN] = ""
    frame["EWB S.No."] = range(1, len(frame.index) + 1)
    return frame


def _resolve_place_of_supply(row: pd.Series) -> str:
    source_pos = str(row.get("Place of Supply") or "").strip()
    state_code = state_code_from_place_of_supply(source_pos)
    if state_code:
        return state_code
    buyer_gstin = str(row.get("Buyer GSTIN") or "").strip()
    return buyer_gstin[:2] if len(buyer_gstin) == 15 else ""


def _derive_missing_tax_split(frame: pd.DataFrame, *, selected_gstin: str) -> pd.DataFrame:
    working = frame.copy()
    working["Tax Split Source"] = ""
    tax_columns = ("IGST Value", "CGST Value", "SGST Value")
    missing_split = working[list(tax_columns)].abs().sum(axis=1).eq(0)
    eligible = missing_split & working["Assessable Value"].ne(0) & working["Rate"].ne(0) & working["Place of Supply"].ne("")
    for index, row in working[eligible].iterrows():
        split = derive_gst_split_from_pos_and_rate(
            supplier_gstin=selected_gstin,
            place_of_supply=row.get("Place of Supply"),
            taxable_value=row.get("Assessable Value"),
            rate=row.get("Rate"),
            applicable_rate_percent=row.get("Applicable Tax Rate %"),
        )
        if not split.is_derived:
            continue
        working.at[index, "IGST Value"] = split.igst
        working.at[index, "CGST Value"] = split.cgst
        working.at[index, "SGST Value"] = split.sgst
        working.at[index, "Tax Split Source"] = "Derived from POS and rate"
    return working


def _annotate_ewb_duplicates(frame: pd.DataFrame) -> pd.DataFrame:
    working = frame.copy()
    active_mask = working["status"].str.casefold().eq("active")
    for key, group in working[active_mask & working["Normalized Document Key"].ne("")].groupby("Normalized Document Key", sort=False):
        if len(group.index) <= 1:
            continue
        signature_columns = (
            "Document Date", "Buyer GSTIN", "Assessable Value", "IGST Value",
            "CGST Value", "SGST Value", "CESS Value", "Total Invoice Value",
            "Supply Type", "Doc.Type",
        )
        identical = len(group[list(signature_columns)].drop_duplicates()) == 1
        duplicate_type = "Identical Active Duplicate" if identical else "Conflicting Active Duplicate"
        working.loc[group.index, "Duplicate Group"] = key
        working.loc[group.index, "Duplicate Type"] = duplicate_type
        working.loc[group.index, "Duplicate Count"] = len(group.index)
        if identical:
            keeper = group.index[0]
            excluded = list(group.index[1:])
            working.loc[keeper, "Counted in Totals"] = "Yes"
            working.loc[keeper, "Duplicate Excluded Value"] = round(
                float(pd.to_numeric(group.iloc[1:]["Assessable Value"], errors="coerce").fillna(0).sum()), 2
            )
            working.loc[excluded, "Counted in Totals"] = "Duplicate Excluded"
        else:
            working.loc[group.index, "Counted in Totals"] = "Pending Manual Decision"
    return working


def _ewb_document_type(value: object) -> str:
    text = str(value or "").strip().casefold()
    if text == "tax invoice":
        return "B2B"
    if text == "credit note":
        return "CREDIT NOTE"
    if text == "debit note":
        return "DEBIT NOTE"
    return "OTHER"


def _prepare_gstr1_dataframe(rows: list[dict[str, object]], *, selected_gstin: str) -> pd.DataFrame:
    mapped: list[dict[str, object]] = []
    for index, row in enumerate(rows, start=1):
        section = str(row.get("section") or "").strip().upper()
        owner = _gstin(row.get("gstin"))
        if owner and owner != selected_gstin:
            raise ValueError("GSTR-1 GSTIN does not match the selected client")
        recipient = _gstin(row.get("recipient_gstin"))
        if not recipient and section in {"B2CL", "EXP", "CDNUR"}:
            recipient = "URP"
        mapped.append({
            **row,
            "Recipient GSTIN": recipient,
            "Recipient name": "",
            "Invoice number": str(row.get("document_no") or "").strip(),
            "Invoice Date": row.get("document_date"),
            "Invoice Value": _num(row.get("document_value")),
            "Taxable value": _num(row.get("taxable_value")),
            "IGST": _num(row.get("igst")),
            "CGST": _num(row.get("cgst")),
            "SGST": _num(row.get("sgst")),
            "Cess": _num(row.get("cess")),
            "Document type": "B2B" if section in {"B2B", "B2CL", "EXP"} else "OTHER",
            "GSTR1 S.No.": index,
            PROLOGUE_NOTE_COLUMN: "",
        })
    frame = pd.DataFrame(mapped)
    if "Invoice Date" in frame:
        frame["Invoice Date"] = frame["Invoice Date"].map(lambda value: None if pd.isna(value) else parse_any_date(value))
    return frame


def _prepare_books_dataframe(frame: pd.DataFrame) -> pd.DataFrame:
    working = frame.copy()
    optional_defaults = {
        "Recipient GSTIN": "", "Recipient name": "", "Invoice number": "",
        "Invoice Date": None, "Taxable value": None, "IGST": None,
        "CGST": None, "SGST": None, "Cess": None, "Document type": "",
        "Invoice Value": 0.0, "GSTR-1 Section": "",
        "HSN/SAC": "", "Goods/Services": "Unknown", "Place of supply": "",
        "Original invoice reference": "", "Movement type": "",
        "EWB expected": "Unknown", "Shipping bill number": "",
        "Shipping bill date": "", "Port code": "", "Supply Treatment": "",
        "Document Status": "Active", "EWB Number": "", "Item Description": "",
        "Remarks": "",
    }
    for column, default in optional_defaults.items():
        if column not in working.columns:
            working[column] = default
    mapped = pd.DataFrame({
        **{column: working[column] for column in working.columns},
        "section": working["GSTR-1 Section"].fillna("").astype(str).str.strip().str.upper().replace("", "BOOKS"),
        "period": working["Invoice Date"].map(_period_from_date),
        "Recipient GSTIN": working["Recipient GSTIN"].fillna("").astype(str).str.strip().str.upper(),
        "Recipient name": working["Recipient name"].fillna("").astype(str).str.strip(),
        "Invoice number": working["Invoice number"].fillna("").astype(str).str.strip(),
        "Invoice Date": working["Invoice Date"],
        "Invoice Value": pd.to_numeric(working["Invoice Value"], errors="coerce").fillna(0.0).round(2),
        "Taxable value": pd.to_numeric(working["Taxable value"], errors="coerce").fillna(0.0).round(2),
        "IGST": pd.to_numeric(working["IGST"], errors="coerce").fillna(0.0).round(2),
        "CGST": pd.to_numeric(working["CGST"], errors="coerce").fillna(0.0).round(2),
        "SGST": pd.to_numeric(working["SGST"], errors="coerce").fillna(0.0).round(2),
        "Cess": pd.to_numeric(working["Cess"], errors="coerce").fillna(0.0).round(2),
        "Document type": working["Document type"].fillna("").astype(str).str.strip(),
        "hsn_code": working["HSN/SAC"].fillna("").astype(str).str.strip(),
        "place_of_supply": working["Place of supply"].fillna("").astype(str).str.strip(),
        "original_invoice_no": working["Original invoice reference"].fillna("").astype(str).str.strip(),
        "movement_type": working["Movement type"].fillna("").astype(str).str.strip(),
        "ewb_expected": working["EWB expected"].fillna("Unknown").astype(str).str.strip(),
        "goods_services": working["Goods/Services"].fillna("Unknown").astype(str).str.strip(),
        "GSTR1 S.No.": range(1, len(working.index) + 1),
    })
    mapped.loc[
        mapped["Recipient GSTIN"].eq("") & mapped["section"].isin({"B2CL", "B2CS", "EXP", "CDNUR"}),
        "Recipient GSTIN",
    ] = "URP"
    mapped.attrs.update(working.attrs)
    return mapped


def _classify_comparison_rows(frame: pd.DataFrame) -> pd.DataFrame:
    working = frame.copy()
    if "goods_services" not in working.columns:
        working["goods_services"] = ""
    if "hsn_code" not in working.columns:
        working["hsn_code"] = ""
    explicit = working["goods_services"].fillna("").astype(str).str.strip().str.title()
    hsn = working["hsn_code"].fillna("").astype(str).str.strip()
    classification = explicit.where(explicit.isin({"Goods", "Services", "Mixed"}), "Unknown")
    classification = classification.mask(classification.eq("Unknown") & hsn.str.startswith("99"), "Services")
    classification = classification.mask(classification.eq("Unknown") & hsn.ne("") & ~hsn.str.startswith("99"), "Goods")
    working["Goods/Services Classification"] = classification
    return working


def _apply_unique_document_aliases(
    ewb_df: pd.DataFrame,
    comparison_df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    ewb = ewb_df.copy()
    comparison = comparison_df.copy()
    comparison["_alias_key"] = comparison["Invoice number"].map(_invoice_key)
    grouped_rows: list[dict[str, object]] = []
    for (key, gstin), group in comparison[comparison["_alias_key"].ne("")].groupby(
        ["_alias_key", "Recipient GSTIN"], dropna=False, sort=False
    ):
        dates = [value for value in group["Invoice Date"].tolist() if isinstance(value, date)]
        grouped_rows.append({
            "key": key,
            "gstin": _gstin(gstin),
            "invoice": group.iloc[0]["Invoice number"],
            "date": min(dates) if dates else None,
            "taxable": round(float(pd.to_numeric(group["Taxable value"], errors="coerce").fillna(0).sum()), 2),
            "section": str(group.iloc[0].get("section") or ""),
            "indices": list(group.index),
        })
    groups_by_date: dict[date, list[dict[str, object]]] = defaultdict(list)
    for order, item in enumerate(grouped_rows):
        item["_order"] = order
        if isinstance(item["date"], date):
            groups_by_date[item["date"]].append(item)
    candidates: list[dict[str, object]] = []
    for index, row in ewb[ewb["Reco Candidate"]].to_dict("index").items():
        ewb_key = _invoice_key(row.get("Doc.No"))
        ewb_date = row.get("Document Date")
        ewb_gstin = _gstin(row.get("Recipient GSTIN"))
        if not groups_by_date or not isinstance(ewb_date, date):
            continue
        export_like = str(row.get("Supply Type") or "").casefold().endswith("export")
        possible = [
            item
            for offset in range(-ROBUST_DATE_TOLERANCE_DAYS, ROBUST_DATE_TOLERANCE_DAYS + 1)
            for item in groups_by_date.get(ewb_date + timedelta(days=offset), ())
            if item["key"] != ewb_key
            and (export_like or item["section"] == "EXP")
            and _gstin_compatible(ewb_gstin, item["gstin"])
            and abs(_num(row.get("Taxable value")) - _num(item["taxable"])) <= 1.0
        ]
        for item in sorted(possible, key=lambda candidate: int(candidate["_order"])):
            candidates.append({
                "ewb_index": index,
                "comparison_key": item["key"],
                "comparison_indices": item["indices"],
                "EWB Document No": row.get("Doc.No"),
                "Comparison Document No": item["invoice"],
                "EWB Date": ewb_date,
                "Comparison Date": item["date"],
                "EWB Taxable": _num(row.get("Taxable value")),
                "Comparison Taxable": _num(item["taxable"]),
                "Date Difference Days": abs((item["date"] - ewb_date).days),
                "Amount Difference": round(_num(row.get("Taxable value")) - _num(item["taxable"]), 2),
            })
    accepted: list[dict[str, object]] = []
    if candidates:
        ewb_counts = Counter(item["ewb_index"] for item in candidates)
        comparison_counts = Counter(item["comparison_key"] for item in candidates)
        for item in candidates:
            unique = ewb_counts[item["ewb_index"]] == 1 and comparison_counts[item["comparison_key"]] == 1
            review = dict(item)
            review["Decision"] = "Accept" if unique else "Pending"
            review["Match Basis"] = (
                "Unique GSTIN-compatible taxable value within Rs.1 and date within 3 days"
                if unique else "Ambiguous alias candidates"
            )
            accepted.append(review)
            if not unique:
                continue
            ewb_index = item["ewb_index"]
            comparison_indices = item["comparison_indices"]
            comparison_invoice = item["Comparison Document No"]
            ewb.at[ewb_index, "Reco Invoice number"] = comparison_invoice
            ewb.at[ewb_index, "Alias Match"] = True
            ewb.at[ewb_index, "Alias Original Document"] = ewb.at[ewb_index, "Doc.No"]
            ewb.at[ewb_index, "Alias Basis"] = review["Match Basis"]
            comparison.loc[comparison_indices, "Alias Match"] = True
            comparison.loc[comparison_indices, "Alias EWB Document"] = item["EWB Document No"]
    comparison = comparison.drop(columns=["_alias_key"], errors="ignore")
    alias_columns = [
        "EWB Document No", "Comparison Document No", "EWB Date", "Comparison Date",
        "EWB Taxable", "Comparison Taxable", "Date Difference Days",
        "Amount Difference", "Decision", "Match Basis",
    ]
    alias_review = pd.DataFrame(accepted)
    alias_review = alias_review.drop(columns=["ewb_index", "comparison_key", "comparison_indices"], errors="ignore")
    return ewb, comparison, alias_review.reindex(columns=alias_columns)


def _gstin_compatible(left: object, right: object) -> bool:
    left_text, right_text = _gstin(left), _gstin(right)
    return left_text == right_text or left_text in {"", "URP"} or right_text in {"", "URP"}


def _aggregate_ewb(frame: pd.DataFrame) -> pd.DataFrame:
    return _aggregate_invoice_rows(
        frame,
        key_columns=("Recipient GSTIN", "Invoice number"),
        sum_invoice_value=False,
        serial_column="EWB S.No.",
    )


def _aggregate_gstr1(frame: pd.DataFrame) -> pd.DataFrame:
    return _aggregate_invoice_rows(
        frame,
        key_columns=("Recipient GSTIN", "Invoice number"),
        sum_invoice_value=True,
        serial_column="GSTR1 S.No.",
    )


def _aggregate_invoice_rows(
    frame: pd.DataFrame,
    *,
    key_columns: tuple[str, str],
    sum_invoice_value: bool,
    serial_column: str,
) -> pd.DataFrame:
    if frame.empty:
        return frame.copy()
    rows: list[dict[str, object]] = []
    for _, group in frame.groupby(list(key_columns), dropna=False, sort=False):
        ordered = group.sort_index()
        row = ordered.iloc[0].to_dict()
        for column in ("Taxable value", "IGST", "CGST", "SGST", "Cess"):
            row[column] = round(float(pd.to_numeric(ordered[column], errors="coerce").fillna(0).sum()), 2)
        if sum_invoice_value:
            row["Invoice Value"] = round(float(pd.to_numeric(ordered["Invoice Value"], errors="coerce").fillna(0).sum()), 2)
        row["Grouped Row Count"] = len(ordered.index)
        row["Grouped Source Rows"] = ", ".join(str(value) for value in ordered[serial_column].tolist())
        rows.append(row)
    return pd.DataFrame(rows)


def _build_ewb_dataset(frame: pd.DataFrame, *, fy: str):
    working = frame.copy().reset_index(drop=True)
    working[RECO_ROW_ID_COLUMN] = working.index.map(lambda index: f"ewb:{index + 1}")
    return working, build_reco_dataset(
        working,
        dataset_id="ewb",
        role="anchor",
        period=fy,
        columns=DatasetColumnMap(
            gstin="Recipient GSTIN",
            invoice_no_raw="Reco Invoice number",
            supplier_name="Recipient name",
            ewb_no="EWB No",
        ),
    )


def _build_gstr1_dataset(frame: pd.DataFrame, *, fy: str):
    working = frame.copy().reset_index(drop=True)
    working[RECO_ROW_ID_COLUMN] = working.index.map(lambda index: f"gstr1:{index + 1}")
    return working, build_reco_dataset(
        working,
        dataset_id="gstr1",
        role="satellite",
        period=fy,
        columns=DatasetColumnMap(gstin="Recipient GSTIN", supplier_name="Recipient name"),
    )


def _build_full_reco(
    *,
    result,
    ewb_df: pd.DataFrame,
    gstr1_df: pd.DataFrame,
    selected_gstin: str,
    comparison_kind: str = COMPARISON_GSTR1,
) -> pd.DataFrame:
    ewb_map = ewb_df.set_index(RECO_ROW_ID_COLUMN, drop=False).to_dict("index")
    gstr1_map = gstr1_df.set_index(RECO_ROW_ID_COLUMN, drop=False).to_dict("index")
    rows: list[dict[str, object]] = []
    used_ewb: set[str] = set()
    used_gstr1: set[str] = set()
    for pair in result.matched_pairs:
        detail = pair.dataset_matches.get("gstr1")
        if detail is None:
            continue
        ewb_source = ewb_map[pair.anchor_row_id]
        comparison_source = gstr1_map[detail.row_id]
        nonstandard = not bool(ewb_source.get("Primary Reco"))
        used_ewb.add(pair.anchor_row_id)
        used_gstr1.add(detail.row_id)
        if nonstandard and float(pair.score or 0) < ROBUST_RECOVERY_SCORE:
            ewb_only = _rename_books_to_ewb(
                build_unmatched_row(ewb_source, None, "Cancelled EWB" if str(ewb_source.get("status") or "").casefold() == "cancelled" else "EWB Only - Non-standard Document", pair.score, "both"),
                ewb_source,
            )
            ewb_only["Status Detail"] = f"Candidate score {pair.score:.1f} is below recovery threshold {ROBUST_RECOVERY_SCORE:g}"
            comparison_only = _rename_books_to_ewb(
                build_unmatched_row(None, comparison_source, "In GSTR1, Not in EWB", pair.score, "both"),
                {},
            )
            comparison_only["Status Detail"] = "Non-standard EWB candidate was not accepted"
            rows.extend((ewb_only, comparison_only))
            continue
        row = build_matched_row(
            ewb_source,
            comparison_source,
            pair.tier,
            pair.score,
            detail.match_step,
            detail.tier_cap_reasons,
            detail.signals,
            detail.trace_buckets,
            "both",
        )
        row = _rename_books_to_ewb(row, ewb_source)
        classification = str(comparison_source.get("Goods/Services Classification") or "Unknown")
        row["Goods/Services Classification"] = classification
        row["Review Reason"] = ""
        if str(ewb_source.get("Duplicate Type") or "") == "Conflicting Active Duplicate":
            row["Status"] = "Conflicting EWB Duplicate - Manual Decision"
            row["Review Reason"] = "Conflicting active EWB values share the same normalized document number"
        elif str(ewb_source.get("Duplicate Type") or "") == "Identical Active Duplicate":
            row["Status"] = "Matched - Identical Active EWB Duplicate"
            row["Review Reason"] = "One active record counted; identical duplicates excluded"
        elif str(ewb_source.get("status") or "").casefold() == "cancelled":
            row["Status"] = "Cancelled EWB found in comparison - Review"
            row["Review Reason"] = "Cancelled EWB has strong matching markers"
        elif classification == "Services":
            hsn = str(ewb_source.get("Main HSN Code") or "").strip()
            row["Status"] = "Goods/Service Classification Conflict" if hsn and not hsn.startswith("99") else "EWB Raised for Service - Review"
            row["Review Reason"] = "Service-classified invoice has a matching EWB; confirm whether goods moved"
        elif bool(ewb_source.get("Alias Match")):
            row["Status"] = "Matched through Document Alias - Review"
            row["Review Reason"] = str(ewb_source.get("Alias Basis") or "")
        elif nonstandard:
            row["Status"] = "Matched - Non-standard EWB - Review"
            row["Review Reason"] = f"{ewb_source.get('Supply Type', '')} / {ewb_source.get('Doc.Type', '')}; score {pair.score:.1f}"
        row["Comparison Kind"] = comparison_kind
        rows.append(row)
    for item in result.unmatched.get("ewb", []):
        if item.row_id in used_ewb:
            continue
        source = ewb_map[item.row_id]
        cancelled = str(source.get("status") or "").casefold() == "cancelled"
        unmatched_status = "Cancelled EWB" if cancelled else ("In EWB, Not in GSTR1" if bool(source.get("Primary Reco")) else "EWB Only - Non-standard Document")
        row = build_unmatched_row(source, None, unmatched_status, item.best_score, "both")
        row = _rename_books_to_ewb(row, source)
        if not bool(source.get("Primary Reco")):
            row["Status Detail"] = ("Conflicting active duplicate; manual decision required"
                                    if source.get("Duplicate Type") == "Conflicting Active Duplicate"
                                    else f"{source.get('Supply Type', '')} / {source.get('Doc.Type', '')}")
        decision = classify_tn_ewb_requirement(
            supplier_gstin=selected_gstin,
            place_of_supply=str(source.get("Place of Supply") or ""),
            invoice_value=_num(source.get("Invoice Value")),
            hsn=str(source.get("Main HSN Code") or ""),
            ewb_exists=True,
        )
        if not cancelled and decision.status.startswith("voluntary_"):
            row["Status"] = f"{decision.display} - no GSTR1 match"
            row["Status Detail"] = decision.notes
        row["EWB Rule Reference"] = decision.notification_reference
        row["EWB Exemption Item"] = decision.exemption_item
        row["EWB Rule Match Type"] = decision.match_type
        rows.append(row)
    for item in result.unmatched.get("gstr1", []):
        if item.row_id in used_gstr1:
            continue
        source = gstr1_map[item.row_id]
        row = build_unmatched_row(None, source, "In GSTR1, Not in EWB", item.best_score, "both")
        row = _rename_books_to_ewb(row, {})
        decision = classify_tn_ewb_requirement(
            supplier_gstin=selected_gstin,
            place_of_supply=str(source.get("place_of_supply") or ""),
            invoice_value=_num(source.get("Invoice Value")),
            hsn=str(source.get("hsn_code") or ""),
            ewb_exists=False,
        )
        classification = str(source.get("Goods/Services Classification") or "Unknown")
        if classification == "Services":
            row["Status"] = "EWB N/A - Service"
            row["Status Detail"] = "Classified as service; confirm no goods movement"
        elif str(source.get("section") or "") == "EXP":
            row["Status"] = "EWB Missing - Export Review"
            row["Status Detail"] = "Export goods movement requires review; no automatic exemption applied"
        else:
            row["Status"] = decision.display
            row["Status Detail"] = (
                CREDIT_NOTE_EWB_MOVEMENT_DETAIL
                if str(source.get("section") or "").upper() in CREDIT_NOTE_SECTIONS and decision.status == "ewb_missing"
                else decision.notes
            )
        row["EWB Rule Reference"] = decision.notification_reference
        row["EWB Exemption Item"] = decision.exemption_item
        row["EWB Rule Match Type"] = decision.match_type
        row["Goods/Services Classification"] = classification
        row["Comparison Kind"] = comparison_kind
        rows.append(row)
    return pd.DataFrame(rows)


def _rename_books_to_ewb(row: dict[str, object], source: dict[str, object]) -> dict[str, object]:
    renamed = {
        (key.replace("Books", "EWB") if key.startswith("Books") else key): value
        for key, value in row.items() if key != "Books Recipient Name"
    }
    renamed["EWB No"] = source.get("EWB No", "")
    renamed["EWB Status"] = source.get("status", "")
    renamed["EWB_S.No."] = source.get("EWB S.No.", "")
    renamed["EWB Document Type"] = source.get("Doc.Type", "")
    renamed["EWB Supply Type"] = source.get("Supply Type", "")
    renamed["Outside Selected FY"] = source.get("Outside Selected FY", False)
    renamed["EWB Customer Name"] = source.get("Customer Name", "")
    renamed["EWB Customer Address"] = source.get("Customer Address", "")
    renamed["Name/Address Split Method"] = source.get("Name/Address Split Method", "")
    renamed["Name/Address Split Token"] = source.get("Name/Address Split Token", "")
    renamed["Duplicate Group"] = source.get("Duplicate Group", "")
    renamed["Duplicate Type"] = source.get("Duplicate Type", "")
    renamed["Duplicate Count"] = source.get("Duplicate Count", 1)
    renamed["Duplicate Excluded Value"] = source.get("Duplicate Excluded Value", 0)
    renamed["Counted in Totals"] = source.get("Counted in Totals", "No" if not source else "Yes")
    renamed["Counted in Active Turnover"] = source.get("Counted in Active Turnover", False)
    renamed["Manual Decision"] = source.get("Manual Decision", "Pending")
    renamed["Alias Match"] = source.get("Alias Match", False)
    renamed["Alias Original Document"] = source.get("Alias Original Document", "")
    renamed["Alias Basis"] = source.get("Alias Basis", "")
    renamed.setdefault("EWB Rule Reference", "")
    renamed.setdefault("EWB Exemption Item", "")
    renamed.setdefault("EWB Rule Match Type", "")
    return renamed


def _build_exceptions(
    *,
    ewb_df: pd.DataFrame,
    gstr1_df: pd.DataFrame,
    full_reco: pd.DataFrame,
    selected_gstin: str,
) -> pd.DataFrame:
    gstr1_index = {
        (_gstin(row.get("Recipient GSTIN")), _invoice_key(row.get("Invoice number"))): row
        for row in gstr1_df.to_dict("records")
        if str(row.get("Invoice number") or "").strip()
    }
    exceptions: list[dict[str, object]] = []
    for row in ewb_df.to_dict("records"):
        reasons: list[str] = []
        matched = gstr1_index.get((_gstin(row.get("Recipient GSTIN")), _invoice_key(row.get("Invoice number"))))
        status = str(row.get("status") or "").strip().casefold()
        doc_type = str(row.get("Doc.Type") or "").strip().casefold()
        supply_type = str(row.get("Supply Type") or "").strip().casefold()
        if bool(row.get("Outside Selected FY")):
            reasons.append("Outside selected FY")
        if bool(row.get("Seller GSTIN Mismatch")):
            reasons.append("Foreign seller GSTIN permitted by review")
        if bool(row.get("Buyer GSTIN Disagreement")):
            reasons.append("TO GSTIN differs from Other Party GSTIN")
        if bool(row.get("Split Group Candidate")):
            reasons.append("Multiple EWB rows share buyer GSTIN + invoice number; prologue review required")
        if str(row.get("Duplicate Type") or ""):
            reasons.append(str(row.get("Duplicate Type")))
        if status == "cancelled":
            reasons.append("Cancelled EWB found in GSTR 1" if matched else "Cancelled EWB - no GSTR1 match")
        if doc_type == "bill of supply":
            reasons.append("Bill of Supply")
            if any(abs(_num(row.get(column))) > 0 for column in ("IGST", "CGST", "SGST", "Cess")):
                reasons.append("Bill of Supply has non-zero tax")
            if matched:
                reasons.append("Bill of Supply invoice identity found in taxable GSTR1")
        if doc_type == "delivery challan":
            reasons.append("Delivery Challan")
        if supply_type == "outward job work":
            reasons.append("Outward Job Work")
        if not bool(row.get("Primary Reco")) and not reasons:
            reasons.append("Excluded from primary EWB reconciliation")
        if reasons:
            exceptions.append({
                "Exception": " | ".join(reasons),
                "EWB No": row.get("EWB No", ""),
                "EWB Status": row.get("status", ""),
                "Supply Type": row.get("Supply Type", ""),
                "Document Type": row.get("Doc.Type", ""),
                "Document No": row.get("Doc.No", ""),
                "Document Date": row.get("Document Date"),
                "From GSTIN": row.get("From GSTIN", ""),
                "TO GSTIN": row.get("TO GSTIN", ""),
                "Other Party GSTIN": row.get("Other Party GSTIN", ""),
                "Assessable Value": row.get("Assessable Value", 0),
                "IGST": row.get("IGST", 0),
                "CGST": row.get("CGST", 0),
                "SGST": row.get("SGST", 0),
                "Cess": row.get("Cess", 0),
                "Total Invoice Value": row.get("Total Invoice Value", 0),
                "Matched GSTR1 Section": (matched or {}).get("section", ""),
                "Matched GSTR1 Invoice": (matched or {}).get("Invoice number", ""),
                "Source File": row.get("Source File", ""),
                "Source Row": row.get("Source Row", ""),
            })
    if not full_reco.empty:
        anomaly_rows = full_reco[
            full_reco["Status"].astype(str).isin({
                "In EWB, Not in GSTR1",
                "Voluntary EWB - below threshold - no GSTR1 match",
                "Voluntary EWB - exempt HSN - no GSTR1 match",
                "EWB Missing (above threshold)",
            })
        ]
        for row in anomaly_rows.to_dict("records"):
            exceptions.append({
                "Exception": row.get("Status", ""),
                "Document No": row.get("EWB Inv. No.", row.get("GSTR1 Inv. No.", "")),
                "Assessable Value": row.get("EWB Taxbl. Val.", row.get("GSTR1 Taxbl. Val.", 0)),
                "Matched GSTR1 Invoice": row.get("GSTR1 Inv. No.", ""),
            })
    return pd.DataFrame(exceptions)


def _build_duplicate_review(ewb_df: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "Duplicate Group", "Duplicate Type", "Duplicate Count", "Document No",
        "Document Date", "GSTIN", "Assessable Value", "IGST", "CGST", "SGST",
        "Status", "Supply Type", "Document Type", "Counted in Totals",
        "Duplicate Excluded Value", "Source File", "Source Row", "Manual Decision",
    ]
    duplicate_rows = ewb_df[ewb_df["Duplicate Type"].astype(str).str.strip().ne("")]
    return pd.DataFrame([{
        "Duplicate Group": row.get("Duplicate Group", ""),
        "Duplicate Type": row.get("Duplicate Type", ""),
        "Duplicate Count": row.get("Duplicate Count", 1),
        "Document No": row.get("Doc.No", ""),
        "Document Date": row.get("Document Date"),
        "GSTIN": row.get("Recipient GSTIN", ""),
        "Assessable Value": row.get("Assessable Value", 0),
        "IGST": row.get("IGST", 0),
        "CGST": row.get("CGST", 0),
        "SGST": row.get("SGST", 0),
        "Status": row.get("status", ""),
        "Supply Type": row.get("Supply Type", ""),
        "Document Type": row.get("Doc.Type", ""),
        "Counted in Totals": row.get("Counted in Totals", ""),
        "Duplicate Excluded Value": row.get("Duplicate Excluded Value", 0),
        "Source File": row.get("Source File", ""),
        "Source Row": row.get("Source Row", ""),
        "Manual Decision": row.get("Manual Decision", "Pending"),
    } for row in duplicate_rows.to_dict("records")], columns=columns)


def _economic_ewb_mask(frame: pd.DataFrame) -> pd.Series:
    """Count active outward sales once, including bills held out only by document type."""
    series = lambda key, default="": frame.get(key, pd.Series(default, index=frame.index)).fillna(default)
    counted = series("Counted in Totals", "Yes").astype(str)
    return (
        series("status").astype(str).str.casefold().eq("active")
        & series("Supply Type").astype(str).str.casefold().isin({"outward supply", "outward export"})
        & series("Doc.Type").astype(str).str.casefold().isin({"tax invoice", "bill of supply"})
        & ~series("Outside Selected FY", False).astype(bool)
        & ~series("Seller GSTIN Mismatch", False).astype(bool)
        & (counted.eq("Yes") | (counted.eq("Pending Manual Decision")
           & series("Doc.Type").astype(str).str.casefold().eq("bill of supply")
           & ~series("Duplicate Type").eq("Conflicting Active Duplicate")))
    )


def _gstr1_sales_populations(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    section = frame.get("section", pd.Series("", index=frame.index)).fillna("").astype(str).str.upper()
    rate = pd.to_numeric(frame.get("rate", pd.Series(0, index=frame.index)), errors="coerce").fillna(0)
    book_zero = section.eq("BOOKS") & frame[["IGST", "CGST", "SGST", "Cess"]].abs().sum(axis=1).eq(0)
    zero = section.eq("NIL") | (section.eq("B2CS") & rate.eq(0)) | book_zero
    sales = section.isin({"B2B", "B2CL", "B2CS", "EXP", "CDNR", "CDNUR", "BOOKS"})
    return frame[sales & ~zero], frame[zero]


def _build_department_comparison(ewb_df: pd.DataFrame, gstr1_df: pd.DataFrame, *, comparison_label: str = "GSTR-1") -> pd.DataFrame:
    active = ewb_df[_economic_ewb_mask(ewb_df)]
    tax = active[["IGST", "CGST", "SGST", "Cess"]].abs().sum(axis=1).ne(0)
    taxable, zero = _gstr1_sales_populations(gstr1_df)
    amounts = (
        ("Taxable supplies, net of credit notes", taxable["Taxable value"].sum(), active.loc[tax, "Taxable value"].sum()),
        ("Nil/zero-tax supplies, including B2CS 0%", zero["Taxable value"].sum(), active.loc[~tax, "Taxable value"].sum()),
    )
    amounts += (("Total", sum(row[1] for row in amounts), sum(row[2] for row in amounts)),)
    return pd.DataFrame([{
        "Particulars": label, comparison_label: round(float(gstr1), 2), "Active EWB": round(float(ewb), 2),
        f"{comparison_label} less EWB": round(float(gstr1 - ewb), 2),
    } for label, gstr1, ewb in amounts])


def _turnover_heads(frame: pd.DataFrame, *, taxable: str, igst: str, cgst: str, sgst: str) -> dict[str, float]:
    if frame.empty:
        return {"SGST Turnover": 0.0, "CGST Turnover": 0.0, "IGST Turnover": 0.0, "Display Total": 0.0, "Economic Taxable": 0.0}
    taxable_values = pd.to_numeric(frame[taxable], errors="coerce").fillna(0.0)
    intra = taxable_values[(pd.to_numeric(frame[cgst], errors="coerce").fillna(0).abs() > 0) | (pd.to_numeric(frame[sgst], errors="coerce").fillna(0).abs() > 0)].sum()
    inter = taxable_values[pd.to_numeric(frame[igst], errors="coerce").fillna(0).abs() > 0].sum()
    return {
        "SGST Turnover": round(float(intra), 2),
        "CGST Turnover": round(float(intra), 2),
        "IGST Turnover": round(float(inter), 2),
        "Display Total": round(float(intra * 2 + inter), 2),
        "Economic Taxable": round(float(taxable_values.sum()), 2),
    }


def _build_bill_of_supply_summary(ewb_df: pd.DataFrame, gstr1_df: pd.DataFrame, *, comparison_label: str = "GSTR-1") -> pd.DataFrame:
    active = ewb_df[_economic_ewb_mask(ewb_df)]
    zero = active[active[["IGST", "CGST", "SGST", "Cess"]].abs().sum(axis=1).eq(0)]
    bills = zero[zero["Doc.Type"].str.casefold().eq("bill of supply")]
    invoices = zero[zero["Doc.Type"].str.casefold().eq("tax invoice")]
    _, nil_rows = _gstr1_sales_populations(gstr1_df)
    bill_totals = bills.groupby("Period")["Taxable value"].sum()
    invoice_totals = invoices.groupby("Period")["Taxable value"].sum()
    gstr1_totals = nil_rows.groupby("period")["Taxable value"].sum()
    periods = sorted(set(bill_totals.index) | set(invoice_totals.index) | set(gstr1_totals.index))
    return pd.DataFrame([{
        "Period": period,
        "EWB Bill of Supply": round(float(bill_totals.get(period, 0)), 2),
        "EWB Zero-tax Invoices": round(float(invoice_totals.get(period, 0)), 2),
        "Active EWB Nil/Zero-tax": round(float(bill_totals.get(period, 0) + invoice_totals.get(period, 0)), 2),
        ("GSTR1 NIL/Exempt + B2CS 0%" if comparison_label == "GSTR-1" else f"{comparison_label} Nil/Zero-tax"): round(float(gstr1_totals.get(period, 0)), 2),
        f"{comparison_label} less EWB": round(float(gstr1_totals.get(period, 0) - bill_totals.get(period, 0) - invoice_totals.get(period, 0)), 2),
    } for period in periods])


def _build_b2c_summary(ewb_df: pd.DataFrame, gstr1_df: pd.DataFrame) -> pd.DataFrame:
    ewb_b2c = ewb_df[
        ewb_df["Department Scope"]
        & ewb_df["Recipient GSTIN"].eq("URP")
    ].copy()
    gstr1_b2cs = gstr1_df[gstr1_df["section"].eq("B2CS")].copy()
    if not ewb_b2c.empty:
        ewb_b2c["Aggregate Key"] = ewb_b2c.apply(
            lambda row: f"{row.get('Period', '')}|{row.get('Place of Supply', '')}|{row.get('Derived Rate', '')}",
            axis=1,
        )
    if not gstr1_b2cs.empty:
        gstr1_b2cs["Aggregate Key"] = gstr1_b2cs.apply(
            lambda row: f"{row.get('period', '')}|{str(row.get('place_of_supply') or '')[:2]}|{_num(row.get('rate'))}",
            axis=1,
        )
    ewb_totals = ewb_b2c.groupby("Aggregate Key")["Taxable value"].sum() if not ewb_b2c.empty else pd.Series(dtype=float)
    gstr1_totals = gstr1_b2cs.groupby("Aggregate Key")["Taxable value"].sum() if not gstr1_b2cs.empty else pd.Series(dtype=float)
    keys = sorted(set(ewb_totals.index) | set(gstr1_totals.index))
    return pd.DataFrame([{
        "Period + POS + Rate": key,
        "EWB B2C Taxable": round(float(ewb_totals.get(key, 0)), 2),
        "GSTR1 B2CS Taxable": round(float(gstr1_totals.get(key, 0)), 2),
        "Difference": round(float(ewb_totals.get(key, 0) - gstr1_totals.get(key, 0)), 2),
    } for key in keys])


def _build_status_summary(full_reco: pd.DataFrame) -> pd.DataFrame:
    if full_reco.empty:
        return pd.DataFrame(columns=["Status", "Count"])
    working = full_reco.copy()
    counted = working.get("Counted in Active Turnover", working.get("Counted in Totals", pd.Series("Yes", index=working.index)).fillna("Yes").astype(str).eq("Yes")).fillna(False).astype(bool)
    for column in (
        "EWB Taxbl. Val.", "EWB IGST", "EWB CGST", "EWB SGST", "EWB Cess",
        "GSTR1 Taxbl. Val.", "GSTR1 IGST", "GSTR1 CGST", "GSTR1 SGST", "GSTR1 Cess",
    ):
        working[column] = pd.to_numeric(working.get(column, 0), errors="coerce").fillna(0.0)
        if column.startswith("EWB "):
            working.loc[~counted, column] = 0.0
    summary = working.groupby("Status", dropna=False).agg(
        Count=("Status", "size"),
        **{
            "EWB Taxable": ("EWB Taxbl. Val.", "sum"),
            "EWB IGST": ("EWB IGST", "sum"),
            "EWB CGST": ("EWB CGST", "sum"),
            "EWB SGST": ("EWB SGST", "sum"),
            "EWB Cess": ("EWB Cess", "sum"),
            "GSTR1 Taxable": ("GSTR1 Taxbl. Val.", "sum"),
            "GSTR1 IGST": ("GSTR1 IGST", "sum"),
            "GSTR1 CGST": ("GSTR1 CGST", "sum"),
            "GSTR1 SGST": ("GSTR1 SGST", "sum"),
            "GSTR1 Cess": ("GSTR1 Cess", "sum"),
        },
    ).reset_index()
    denominator = max(1, int(len(working.index)))
    summary["% of EWB Reco Rows"] = summary["Count"].map(lambda value: round(float(value) / denominator, 4))
    return summary


def _build_partywise(full_reco: pd.DataFrame, ewb_df: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "GSTIN", "Customer Name", "Customer Address", "Classification",
        "EWB Count", "GSTR1 Count", "Exact", "Strong", "Probable", "Mismatch",
        "EWB Only", "GSTR1 Only", "Voluntary", "Cancelled",
        "EWB Taxable", "EWB IGST", "EWB CGST", "EWB SGST", "EWB Cess",
        "GSTR1 Taxable", "GSTR1 IGST", "GSTR1 CGST", "GSTR1 SGST", "GSTR1 Cess",
        "At Risk Taxable", "Action",
    ]
    if full_reco.empty and ewb_df.empty:
        return pd.DataFrame(columns=columns)
    grouped: dict[tuple[str, str], dict[str, object]] = {}
    for row in full_reco.to_dict("records"):
        ewb_gstin = _gstin(row.get("EWB GSTIN"))
        gstr1_gstin = _gstin(row.get("GSTR1 GSTIN"))
        gstin = ewb_gstin or gstr1_gstin
        name = str(row.get("EWB Customer Name") or row.get("GSTR1 Recipient Name") or "").strip()
        address = str(row.get("EWB Customer Address") or "").strip()
        is_b2c = gstin in {"", "URP"}
        key = ("B2C", _party_name_key(name)) if is_b2c else ("GSTIN", gstin)
        display_gstin = "B2C" if is_b2c else gstin
        party = grouped.setdefault(key, {
            "GSTIN": display_gstin,
            "Customer Name": name or ("B2C" if is_b2c else ""),
            "Customer Address": address,
            "Classification": "B2C" if is_b2c else "B2B",
            **{column: 0 for column in columns[4:-1]},
            "Action": "",
        })
        if name and not party["Customer Name"]:
            party["Customer Name"] = name
        if address and not party["Customer Address"]:
            party["Customer Address"] = address
        status = str(row.get("Status") or "")
        tier = str(row.get("ALGO TIER") or status)
        if ewb_gstin or str(row.get("EWB Inv. No.") or "").strip():
            party["EWB Count"] += 1
        if gstr1_gstin or str(row.get("GSTR1 Inv. No.") or "").strip():
            party["GSTR1 Count"] += 1
        bucket = _partywise_status_bucket(status, tier)
        if bucket:
            party[bucket] += 1
        for target, source in (
            ("EWB Taxable", "EWB Taxbl. Val."), ("EWB IGST", "EWB IGST"),
            ("EWB CGST", "EWB CGST"), ("EWB SGST", "EWB SGST"), ("EWB Cess", "EWB Cess"),
            ("GSTR1 Taxable", "GSTR1 Taxbl. Val."), ("GSTR1 IGST", "GSTR1 IGST"),
            ("GSTR1 CGST", "GSTR1 CGST"), ("GSTR1 SGST", "GSTR1 SGST"), ("GSTR1 Cess", "GSTR1 Cess"),
        ):
            party[target] = round(_num(party[target]) + _num(row.get(source)), 2)
        if bucket in {"Probable", "Mismatch", "EWB Only", "GSTR1 Only", "Cancelled"}:
            party["At Risk Taxable"] = round(
                _num(party["At Risk Taxable"])
                + max(_num(row.get("EWB Taxbl. Val.")), _num(row.get("GSTR1 Taxbl. Val."))),
                2,
            )
    represented_cancelled = {str(row.get("EWB_S.No.")) for row in full_reco.to_dict("records")
                             if str(row.get("Status") or "").startswith("Cancelled EWB")}
    cancelled = ewb_df[ewb_df["status"].str.casefold().eq("cancelled")]
    for row in cancelled.to_dict("records"):
        if str(row.get("EWB S.No.")) in represented_cancelled:
            continue
        gstin = _gstin(row.get("Recipient GSTIN"))
        name = str(row.get("Customer Name") or "").strip()
        address = str(row.get("Customer Address") or "").strip()
        is_b2c = gstin in {"", "URP"}
        key = ("B2C", _party_name_key(name)) if is_b2c else ("GSTIN", gstin)
        party = grouped.setdefault(key, {
            "GSTIN": "B2C" if is_b2c else gstin,
            "Customer Name": name or ("B2C" if is_b2c else ""),
            "Customer Address": address,
            "Classification": "B2C" if is_b2c else "B2B",
            **{column: 0 for column in columns[4:-1]},
            "Action": "",
        })
        party["Cancelled"] += 1
        party["At Risk Taxable"] = round(
            _num(party["At Risk Taxable"]) + _num(row.get("Taxable value")),
            2,
        )
    for party in grouped.values():
        party["Action"] = _partywise_action(party)
    return pd.DataFrame(grouped.values(), columns=columns).sort_values(
        ["At Risk Taxable", "Customer Name"],
        ascending=[False, True],
    ).reset_index(drop=True)


def _partywise_status_bucket(status: str, tier: str) -> str:
    if status.startswith("Cancelled EWB"):
        return "Cancelled"
    if status.startswith("Voluntary EWB"):
        return "Voluntary"
    if "In EWB, Not" in status:
        return "EWB Only"
    if "Missing" in status or "In GSTR1, Not" in status:
        return "GSTR1 Only"
    if tier in {"Exact", "Strong", "Probable", "Mismatch"}:
        return tier
    return ""


def _partywise_action(party: dict[str, object]) -> str:
    actions: list[str] = []
    if _num(party.get("Cancelled")):
        actions.append("Review cancelled EWB")
    if _num(party.get("EWB Only")):
        actions.append("Check GSTR1 omission")
    if _num(party.get("GSTR1 Only")):
        actions.append("Check EWB requirement")
    if _num(party.get("Probable")) or _num(party.get("Mismatch")):
        actions.append("Review matches")
    return "; ".join(actions) or "No action"


def _party_name_key(value: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper()) or "UNNAMED"


def _derived_rate(row: pd.Series) -> float:
    taxable = _num(row.get("Assessable Value"))
    if taxable == 0:
        return 0.0
    tax = sum(_num(row.get(column)) for column in ("IGST Value", "CGST Value", "SGST Value", "CESS Value"))
    return round((tax / taxable) * 100, 2)


def _period_from_date(value: object) -> str:
    return value.strftime("%m%Y") if isinstance(value, date) and not pd.isna(value) else ""


def _invoice_key(value: object) -> str:
    return "".join(character for character in str(value or "").upper() if character.isalnum())


def _gstin(value: object) -> str:
    return str(value or "").strip().upper()


def _num(value: object) -> float:
    try:
        return round(float(value or 0), 2)
    except Exception:
        return 0.0


def _report(callback: Callable[[str], None] | None, message: str) -> None:
    if callback:
        callback(message)


__all__ = [
    "EWB_SOURCE_EWAY_PORTAL",
    "EWB_SOURCE_GST_PORTAL",
    "EwbDemoResult",
    "run_ewb_gstr1_demo",
]
