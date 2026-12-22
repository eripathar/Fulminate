"""Validate original active 2B documents before Purchase Reco combines parts."""
from __future__ import annotations

import re

from Application.processing.parsers.gstr2bjson import GSTR2B_SECTIONS, gstr2b_isd_document_key, is_valid_portal_number


_DOCUMENT_LISTS = {
    "b2b": "inv", "b2ba": "inv", "cdnr": "nt", "cdnra": "nt",
}
_TAX_AMOUNTS = {"txval", "igst", "cgst", "sgst", "cess", "iamt", "camt", "samt", "csamt"}
_DOCUMENT_AMOUNTS = _TAX_AMOUNTS | {"rt", "taxable_value", "val", "ntval", "invoice_value", "note_value"}
_GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9]{3}", re.IGNORECASE)


def _safe_pointer(value: str) -> str:
    return _GSTIN.sub("[GSTIN]", " ".join(value.split()))[:100]


class PurchaseTwoBInputError(ValueError):
    def __init__(self, period: str, source: str, section: str, field: str, reason: str, *, count: int = 1):
        source = _safe_pointer(source)
        section = _safe_pointer(section)
        field = _safe_pointer(field)
        self.details = {"source": source, "period": period, "section": section, "field": field, "count": count}
        super().__init__(f"GSTR-2B for {period}, {source}, {field}: {reason}")


def _object_list(value, period: str, source: str, section: str, field: str) -> list[dict]:
    if not isinstance(value, list):
        raise PurchaseTwoBInputError(period, source, section, field, "Expected an array of objects.")
    for index, entry in enumerate(value):
        if not isinstance(entry, dict):
            raise PurchaseTwoBInputError(period, source, section, f"{field}[{index}]", "Expected an object.")
    return value


def _validate_amounts(value, period: str, source: str, section: str, field: str, amount_fields: set[str]) -> None:
    if isinstance(value, list):
        for index, record in enumerate(value):
            _validate_amounts(record, period, source, section, f"{field}[{index}]", amount_fields)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key.lower() in amount_fields:
                if not is_valid_portal_number(child):
                    raise PurchaseTwoBInputError(
                        period, source, section, f"{field}.{key}", "Expected a finite number or a blank optional value.",
                    )
            elif isinstance(child, (list, dict)):
                _validate_amounts(child, period, source, section, f"{field}.{key}", amount_fields)


def validate_purchase_two_b(payload: dict, *, period: str, source: str) -> None:
    data = payload.get("data", payload)
    sections = data.get("docdata", {})
    if not isinstance(sections, dict):
        raise PurchaseTwoBInputError(period, source, "docdata", "docdata", "Expected an object.")
    for section, entries in sections.items():
        name = section.lower()
        field = f"docdata.{section}"
        if name not in GSTR2B_SECTIONS:
            if entries:
                count = len(entries) if isinstance(entries, (list, dict)) else 1
                raise PurchaseTwoBInputError(
                    period, source, section, field, f"Unsupported active section containing {count} entries.", count=count,
                )
            continue

        records = _object_list(entries, period, source, section, field)
        document_key = _DOCUMENT_LISTS.get(name)
        for index, entry in enumerate(records):
            entry_field = f"{field}[{index}]"
            if name in {"isd", "isda"}:
                keys = tuple(key for key in ("doclist", "doc") if key in entry) or ("doclist",)
            else:
                keys = (document_key,) if document_key else ()
            for key in keys:
                document_field = f"{entry_field}.{key}"
                documents = _object_list(entry.get(key), period, source, section, document_field)
                for doc_index, document in enumerate(documents):
                    if "items" in document:
                        _object_list(document["items"], period, source, section, f"{document_field}[{doc_index}].items")
            if len(keys) == 2:
                try:
                    gstr2b_isd_document_key(entry)
                except ValueError as exc:
                    raise PurchaseTwoBInputError(period, source, section, f"{entry_field}.doclist", str(exc)) from None
            if not keys and "items" in entry:
                _object_list(entry["items"], period, source, section, f"{entry_field}.items")
        _validate_amounts(records, period, source, section, field, _DOCUMENT_AMOUNTS)
    _validate_amounts(data.get("itcsumm"), period, source, "itcsumm", "itcsumm", _TAX_AMOUNTS)
