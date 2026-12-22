"""Convert the shared 2B Conso final projection into safe reco candidates."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Sequence

from Application.processing.exporters.returns.gstr2b_amendments import (
    TAX_FIELDS, _amendment_record, _amounts, _eligibility, _invoice_group_key,
    _normal_date, _normal_doc, _normalise_invoice_rows, _original_document,
    _period_key, project_amendments,
)
from Application.processing.exporters.returns.gstr2b_validation_projection import set_amendment_export_fields
from Application.processing.exporters.returns.gstr2b_rows import GSTR2B_SOURCE_DOCUMENT_COLUMN
from Application.processing.conso.gstr2b_amendment_trace import (
    SECTION_16_REVIEW_NOTE, append_note, is_cross_fy, period_from_date,
)
from Application.processing.algo.v2.scoring_signals import normalize_supplier_name
from .doc_types import RECOGNIZED_TYPES, two_b_doc_type
from .supplier_gstin_mapping import supplier_gstin_issues


@dataclass(frozen=True)
class AmendmentMatchingRows:
    match_rows: list[dict[str, object]]
    amendment_audit_rows: list[dict[str, object]]
    match_source_members: tuple[tuple[int, ...], ...] = ()
    held_source_members: tuple[tuple[int, ...], ...] = ()

    @property
    def review_notice(self) -> str:
        count = sum(row.get("Values") == "Review required" for row in self.amendment_audit_rows)
        return f"; {count} unresolved amendment rows held for review in Amendments" if count else ""

    @property
    def review_diagnostics(self) -> list[dict[str, object]]:
        return [{"code": "AMENDMENT_REVIEW_REQUIRED", "message": self.review_notice.lstrip("; ")}] if self.review_notice else []


def final_rows_for_matching(
    rows: Sequence[Mapping[str, object]], *, trace_rows: Sequence[Mapping[str, object]] = (),
    searched_periods: Sequence[str] = (), export_amendment_fields: bool = False,
    check_supplier_gstin: bool = False,
) -> AmendmentMatchingRows:
    """Return only final, unambiguous 2B values for Purchase Reco.

    ``project_amendments`` deliberately keeps originals in its Conso output for
    auditability.  Reco must not pass those zeroed originals, or ambiguous
    amendment chains, to its candidate engine.
    """
    # Integer identities retain documents which share number/period but
    # differ in date, original reference, or supplier return period.
    issues = supplier_gstin_issues(_supplier_family(row)[0] for source_rows in (rows, trace_rows) for row in source_rows) if check_supplier_gstin else {}
    documents, source_members = _group_source_documents(rows, issues)
    originals, _ = _group_source_documents(trace_rows, issues)
    lookup: dict[tuple[str, str, str], list[tuple[int | None, dict]]] = {}
    by_original_reference: dict[tuple[str, str, str], list[tuple[int | None, dict]]] = {}
    groups: dict[tuple[str, str, str, str], list[int]] = {}
    for index, row in [*enumerate(documents), *((None, row) for row in originals)]:
        source = _source(row)
        if source not in {"B2B", "B2BA", "CDNR", "CDNRA"}:
            continue
        supplier, family = _supplier_family(row)
        number = _normal_doc(row.get("Invoice number"))
        lookup.setdefault((supplier, family, number), []).append((index, row))
        if check_supplier_gstin and source == family:
            by_original_reference.setdefault((family, number, _normal_date(row.get("Invoice Date"))), []).append((index, row))
        if index is not None and source in {"B2BA", "CDNRA"}:
            original, date = _original_document(row, source)
            groups.setdefault((supplier, family, original or _normal_doc(row.get("Invoice number")), date if original else _normal_date(row.get("Invoice Date"))), []).append(index)

    held: set[int] = set()
    links: dict[int, set[int]] = {}
    resolved: dict[int, dict] = {}
    invalid_identity_holds: set[int] = set()
    traced_references: dict[int, dict] = {}
    for indexes in groups.values():
        for index in indexes:
            row = documents[index]
            source = _source(row)
            original, date = _original_document(row, source)
            supplier, family = _supplier_family(row)
            plausible = [
                (other, candidate) for other, candidate in lookup.get((supplier, family, original), [])
                if other != index and _period_key(candidate.get("Period")) <= _period_key(row.get("Period"))
            ] if original else []
            dated = [(other, candidate) for other, candidate in plausible if not date or _normal_date(candidate.get("Invoice Date")) == date]
            candidates = dated or plausible
            if check_supplier_gstin and not dated and original and date:
                possible = [
                    (other, candidate)
                    for other, candidate in by_original_reference.get((family, original, date), [])
                    if _period_key(candidate.get("Period")) < _period_key(row.get("Period"))
                    and _compatible_original(row, candidate)
                ]
                # Cross-supplier links are for an original filed under a bad GSTIN. An invalid
                # amendment with its own original must not claim a valid supplier's invoice.
                other_invalid = len(possible) == 1 and issues.get(_supplier_family(possible[0][1])[0])
                if len(possible) == 1 and (other_invalid or (issues.get(supplier) and not plausible)):
                    candidates = possible
            links[index] = {other for other, _ in candidates if other is not None}
            valid = [candidate for _, candidate in dated if _source(candidate) == family and _period_key(candidate.get("Period")) < _period_key(row.get("Period"))]
            invalid_identity = candidates and (issues.get(supplier) or any(issues.get(_supplier_family(candidate)[0]) for _, candidate in candidates))
            if invalid_identity:
                held.add(index)
                invalid_identity_holds.update({index, *links[index]})
                traced_references.update((id(candidate), candidate) for other, candidate in candidates if other is None)
            elif len(indexes) > 1 or (candidates and (len(valid) != 1 or len(candidates) != 1)):
                held.add(index)
            elif len(valid) == 1:
                resolved[index] = valid[0]
    # A missing reference date must not let a second amendment claim an
    # original already resolved by a dated reference (including trace-only rows).
    owners: dict[tuple[str, ...] | None, list[int]] = {}
    for index, original in resolved.items():
        owners.setdefault(_invoice_group_key(original), []).append(index)
    for indexes in owners.values():
        if len(indexes) > 1:
            held.update(indexes)
    # Undirected explicit-reference edges retain every member of an uncertain
    # chain, without linking unrelated documents by their revised number.
    for index, parents in list(links.items()):
        for parent in parents:
            links.setdefault(parent, set()).add(index)
    pending = list(held)
    while pending:
        for related in links.get(pending.pop(), set()):
            if related not in held:
                held.add(related)
                pending.append(related)

    match_rows: list[dict[str, object]] = []
    audit: list[dict[str, object]] = []
    match_members: list[tuple[int, ...]] = []
    held_members: list[tuple[int, ...]] = []
    superseded = {parent for index in resolved if index not in held for parent in links.get(index, set()) if _source(documents[parent]) in {"B2B", "CDNR"}}
    for index, untouched in enumerate(documents):
        if index in held:
            if index in invalid_identity_holds:
                audit.append(_review_record(untouched, note=_invalid_amendment_note(untouched, issues)))
            else:
                audit.append(_review_record(untouched))
            held_members.append(source_members[index])
            continue
        if index in superseded:
            continue
        original_row = resolved.get(index)
        single = None
        if _source(untouched) in {"B2BA", "CDNRA"}:
            # Scope shared projection to this dated relationship. Its Conso-wide
            # number grouping must not merge independently resolved documents.
            single = project_amendments([untouched], amendment_mode="final", trace_rows=[original_row] if original_row is not None else [], searched_periods=searched_periods)
        row = dict(single.conso_rows[0] if single is not None else untouched)
        row.pop(GSTR2B_SOURCE_DOCUMENT_COLUMN, None)
        if _amounts(row) != _amounts(untouched):
            raise RuntimeError("The effective GSTR-2B document changed signed source amounts.")
        source = str(row.pop("type", row.get("source", "")) or "").strip().upper()
        row["source"] = source
        row["_2b_month"] = format_two_b_months(row.get("Period"), (original_row or {}).get("Period"))
        if source in {"B2BA", "CDNRA"}:
            if original_row is None:
                if export_amendment_fields:
                    set_amendment_export_fields(row, {}, amendment_type="original_unavailable")
                note = "Original amount and prior credit were not verified. Full revised values used for matching and normal 3B suggestions; amendment difference is unknown."
                row["Notes"] = append_note(row.get("Notes"), note)
                record = _review_record(untouched, values="Original unavailable", note=note)
                for field in TAX_FIELDS:
                    record[f"Difference {field.replace(' value', '')}"] = ""
                audit.append(record)
            else:
                # Build audit records for this physical amendment only, avoiding
                # coarse number/period keys when retaining or replacing records.
                _validate_amendment_delta(untouched, original_row, single.amendment_rows)
                for record in single.amendment_rows:
                    if export_amendment_fields and record["Values"] == "Net amendment":
                        set_amendment_export_fields(
                            row, record, amendment_type="existing_original", original_period=str(record["Original Period"]),
                        )
                    record["Notes"] = append_note(record.get("Notes"), _identity_note(original_row if record.get("Values") == "Original invoice" else untouched))
                    audit.append(record)
        match_rows.append(row)
        replaced = sorted(links.get(index, set()) & superseded)
        match_members.append(source_members[index] + tuple(
            member for parent in replaced for member in source_members[parent]
        ))
    for reference in traced_references.values():
        audit.append(_review_record(reference, values="Traced original (unverified)", note=_invalid_amendment_note(reference, issues)))
    return AmendmentMatchingRows(match_rows, audit, tuple(match_members), tuple(held_members))


def _compatible_original(amendment: dict, original: dict) -> bool:
    amended_type = two_b_doc_type({**amendment, "source": _source(amendment)})
    original_type = two_b_doc_type({**original, "source": _source(original)})
    names = [normalize_supplier_name(str(row.get("Supplier name") or "")) for row in (amendment, original)]
    return amended_type in RECOGNIZED_TYPES and amended_type == original_type and (not all(names) or names[0] == names[1])


def _invalid_amendment_note(row: dict, issues: Mapping[str, str]) -> str:
    gstin, _ = _supplier_family(row)
    note = "Unresolved amendment relationship. A supplier GSTIN is invalid; source values retained for review."
    return append_note(note, f"{issues[gstin]}: {gstin}") if issues.get(gstin) else note


def _group_source_documents(rows: Sequence[Mapping[str, object]], issues: Mapping[str, str]) -> tuple[list[dict], list[tuple[int, ...]]]:
    def group_key(row: Mapping[str, object]) -> tuple[str, ...] | None:
        key = _invoice_group_key(row)
        if not issues.get(_supplier_family(row)[0]):
            return key
        document = row.get(GSTR2B_SOURCE_DOCUMENT_COLUMN)
        if isinstance(document, tuple):
            return tuple(str(value) for value in document)
        if key:
            name = normalize_supplier_name(str(row.get("Supplier name") or ""))
            return (*key, name) if name else None
        return key

    members: dict[tuple[str, ...] | int, list[int]] = {}
    for index, row in enumerate(rows):
        members.setdefault(group_key(row) or index, []).append(index)
    documents = _normalise_invoice_rows(rows, group_key=group_key)
    groups = [tuple(indices) for indices in members.values()]
    if len(documents) != len(groups):
        raise RuntimeError("GSTR-2B document grouping did not preserve the accepted source rows.")
    for document, indices in zip(documents, groups):
        source_rows = [_amounts(rows[index]) for index in indices]
        expected = {field: round(sum(row[field] for row in source_rows), 2) for field in TAX_FIELDS}
        if group_key(document) != group_key(rows[indices[0]]) or _amounts(document) != expected:
            raise RuntimeError("GSTR-2B document grouping did not conserve signed source amounts.")
    return documents, groups


def _validate_amendment_delta(revised, original, audit: Sequence[Mapping[str, object]]) -> None:
    original_values, revised_values = _amounts(original), _amounts(revised)
    net = [row for row in audit if row.get("Values") == "Net amendment"]
    expected = {field: round(revised_values[field] - original_values[field], 2) for field in TAX_FIELDS}
    if len(net) != 1 or _amounts(net[0]) != expected:
        raise RuntimeError("The GSTR-2B amendment does not conserve the signed movement from its original.")


def _source(row: Mapping[str, object]) -> str:
    return str(row.get("type") or row.get("source") or "").strip().upper()


def _supplier_family(row: Mapping[str, object]) -> tuple[str, str]:
    return str(row.get("Supplier GSTIN") or "").strip().upper(), "CDNR" if _source(row) in {"CDNR", "CDNRA"} else "B2B"


def _identity_note(row: Mapping[str, object]) -> str:
    original, date = _original_document(row, _source(row))
    return f"Invoice date: {row.get('Invoice Date') or 'unavailable'}; original number: {original or 'unavailable'}; original date: {date or 'unavailable'}; supplier period: {row.get('supprd') or 'unavailable'}."


def _review_record(row: Mapping[str, object], *, values: str = "Review required", note: str = "Unresolved amendment relationship. Held out of automatic matching and suggested figures; source values retained for review.") -> dict[str, object]:
    source = _source(row)
    itc, rcm = _eligibility(row, source)
    _, original_date = _original_document(row, source)
    if source in {"B2BA", "CDNRA"} and is_cross_fy(str(row.get("Period") or ""), period_from_date(original_date)):
        note = append_note(note, SECTION_16_REVIEW_NOTE)
    return _amendment_record(
        values=values, period=str(row.get("Period") or ""), source=source, original_period="",
        invoice=row.get("Invoice number"), itc=itc, rcm=rcm, tax=_amounts(row),
        adjustment={field: 0.0 for field in TAX_FIELDS}, supplier_gstin=row.get("Supplier GSTIN"),
        supplier_period=row.get("supprd"), notes=append_note(append_note(row.get("Notes"), note), _identity_note(row)),
    )


def format_two_b_months(*periods: object) -> str:
    parsed = set()
    for period in periods:
        value = str(period or "").strip()
        if len(value) == 6 and value.isdigit():
            try:
                parsed.add(datetime.strptime(value, "%m%Y"))
            except ValueError:
                pass
    return ", ".join(value.strftime("%b %Y") for value in sorted(parsed))


__all__ = ["AmendmentMatchingRows", "final_rows_for_matching"]
