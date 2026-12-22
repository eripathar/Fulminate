"""Dataset construction extracted from the generic prologue module."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

import pandas as pd

from .normalizer import derive_supply_type, normalize_invoice_no
from .date_values import parse_reco_date
from .prologue_models import DatasetColumnMap
from .records import RecoDataset, RecoRow


def build_reco_dataset(
    df: pd.DataFrame,
    *,
    dataset_id: str,
    role: str = "auto",
    period: str = "",
    columns: DatasetColumnMap = DatasetColumnMap(),
    row_id_prefix: str = "",
    strip_leading_zeros: bool = True,
    strip_fy_suffix: bool = True,
) -> RecoDataset:
    rows: list[RecoRow] = []
    positions = {str(column): offset for offset, column in enumerate(df.columns, start=1)}
    mapped_positions = {
        field: positions.get(column)
        for field, column in {
            "row_id": columns.row_id_column, "invoice": columns.invoice_no_raw,
            "gstin": columns.gstin, "date": columns.invoice_date, "doc_type": columns.doc_type,
            "original": columns.original_inv_ref, "taxable": columns.taxable_value,
            "igst": columns.igst, "cgst": columns.cgst, "sgst": columns.sgst, "cess": columns.cess,
            "irn": columns.irn, "ewb_no": columns.ewb_no, "supplier": columns.supplier_name,
            "ims": columns.ims_status, "feedback": columns.feedback_id, "combined": columns.combined_tax,
            "invoice_value": "Invoice Value", "invoice_provenance": columns.invoice_value_provenance,
            "unresolved_supplier_gstin": columns.unresolved_supplier_gstin,
        }.items()
        if column
    }
    note_position = positions.get("Prologue Note")
    for values in df.itertuples(index=True, name=None):
        index = values[0]
        value = lambda field, default="": _tuple_value(values, mapped_positions.get(field), default)
        if str(_tuple_value(values, note_position, "")).startswith("Excluded:"):
            continue
        base_row_id = _text(value("row_id")).strip() or str(index + 1)
        row_id = f"{row_id_prefix}{base_row_id}" if row_id_prefix and not base_row_id.startswith(row_id_prefix) else base_row_id
        invoice_raw = _text(value("invoice")).strip()
        invoice_norm, was_artifact = normalize_invoice_no(
            invoice_raw,
            strip_leading_zeros=strip_leading_zeros,
            strip_fy_suffix=strip_fy_suffix,
        )
        original_ref = ""
        if columns.original_inv_ref and _text(value("original")).strip():
            original_ref = normalize_invoice_no(
                _text(value("original")).strip(),
                strip_leading_zeros=strip_leading_zeros,
                strip_fy_suffix=strip_fy_suffix,
            )[0]
        igst, cgst, sgst = _number(value("igst")), _number(value("cgst")), _number(value("sgst"))
        provenance = value("invoice_provenance", "absent") if columns.invoice_value_provenance else None
        rows.append(RecoRow(
            row_id=row_id,
            gstin=_text(value("gstin")).strip().upper(),
            invoice_no_raw=invoice_raw,
            invoice_no_norm=invoice_norm,
            invoice_date=_date_value(value("date")),
            doc_type=_doc_type(value("doc_type")),
            original_inv_ref=original_ref,
            taxable_value=_number(value("taxable")),
            igst=igst,
            cgst=cgst,
            sgst=sgst,
            cess=_number(value("cess")),
            supply_type=derive_supply_type(igst, cgst, sgst),
            irn=_text(value("irn")) if columns.irn else "",
            ewb_no=_text(value("ewb_no")) if columns.ewb_no else "",
            supplier_name=_text(value("supplier")).strip() if columns.supplier_name else "",
            ims_status=_text(value("ims")).strip() if columns.ims_status else "",
            invoice_no_was_date_artifact=was_artifact,
            feedback_id=_text(value("feedback")).strip() if columns.feedback_id else "",
            combined_tax_override=_optional_number(value("combined")) if columns.combined_tax else None,
            declared_invoice_value=_optional_number(value("invoice_value")) if provenance == "supplied" else None,
            invoice_value_provenance=provenance,
            unresolved_supplier_gstin=bool(value("unresolved_supplier_gstin", False)),
        ))
    return RecoDataset(dataset_id=dataset_id, rows=rows, role=role, period=period)


def _text(value: object) -> str:
    return "" if value is None or bool(pd.isna(value)) else str(value)


def _number(value: object) -> float:
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        return 0.0


def _optional_number(value: object) -> float | None:
    if value is None:
        return None
    try:
        if bool(pd.isna(value)):
            return None
    except Exception:
        pass
    if str(value).strip() == "":
        return None
    return _number(value)


def _date_value(value: object):
    return parse_reco_date(value)


def _doc_type(value: object) -> str:
    normalized = " ".join(_text(value).strip().upper().split())
    if normalized in {"B2B", "INV", "INVOICE"}:
        return "INV"
    if normalized in {"C", "CN", "CR", "CREDIT NOTE"}:
        return "CDN"
    if normalized in {"D", "DN", "DR", "DEBIT NOTE"}:
        return "DBN"
    return "OTHER"


def _tuple_value(values: tuple[object, ...], position: int | None, default: object = "") -> object:
    return values[position] if position is not None else default
