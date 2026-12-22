"""Data contracts used by generic reconciliation prologue helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

INVOICE_VALUE_PROVENANCE_COLUMN = "_invoice_value_provenance"
TOTAL_TAX_SUPPLIED_COLUMN = "_total_tax_supplied"
TOTAL_TAX_IN_SOURCE_ATTR = "total_tax_in_source"
APPROVED_SUPPLIER_GSTIN = "_approved_supplier_gstin"
MATCHING_SUPPLIER_GSTIN = "_matching_supplier_gstin"
UNRESOLVED_SUPPLIER_GSTIN = "_unresolved_supplier_gstin"
SUPPLIER_GSTIN_INTERNAL_COLUMNS = (APPROVED_SUPPLIER_GSTIN, MATCHING_SUPPLIER_GSTIN, UNRESOLVED_SUPPLIER_GSTIN)


@dataclass(frozen=True)
class PrologueSchema:
    label: str
    required_columns: tuple[str, ...]
    column_aliases: Mapping[str, str] = field(default_factory=dict)
    numeric_columns: tuple[str, ...] = ()
    text_columns: tuple[str, ...] = ()
    invoice_column: str = "Invoice number"
    gstin_column: str = "Supplier GSTIN"
    invoice_date_column: str = "Invoice Date"
    doc_type_column: str = "Document type"
    notes_column: str = "Prologue Note"
    defaults: Mapping[str, object] = field(default_factory=dict)
    zero_tax_heads_are_absent: bool = False


@dataclass(frozen=True)
class DatasetColumnMap:
    gstin: str = "Supplier GSTIN"
    invoice_no_raw: str = "Invoice number"
    invoice_date: str = "Invoice Date"
    doc_type: str = "Document type"
    original_inv_ref: str | None = None
    taxable_value: str = "Taxable value"
    igst: str = "IGST"
    cgst: str = "CGST"
    sgst: str = "SGST"
    cess: str = "Cess"
    supplier_name: str | None = "Supplier name"
    irn: str | None = None
    ewb_no: str | None = None
    ims_status: str | None = None
    feedback_id: str | None = None
    combined_tax: str | None = "_authoritative_total_tax"
    row_id_column: str = "_reco_row_id"
    invoice_value_provenance: str | None = None
    unresolved_supplier_gstin: str | None = None
