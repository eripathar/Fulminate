"""Optional, conservative bridge to the existing sparse-register candidate helper."""
from __future__ import annotations

from collections import defaultdict
from math import isfinite

import pandas as pd
from Application.processing.algo.v2.records import RecoRow, RecoDataset, StrictModel
from Application.processing.algo.v2.normalizer import normalize_invoice_no
from Application.processing.reco.common.minimal_register import (
    MINIMAL_AMOUNT_COLUMNS, prepare_sparse_register,
    minimal_candidate_pairs,
)


class SparseRow(RecoRow):
    taxable_value: float | None = None
    igst: float | None = None
    cgst: float | None = None
    sgst: float | None = None
    cess: float | None = None


class SparseDataset(RecoDataset):
    rows: list[SparseRow]


class SparseRequest(StrictModel):
    datasets: list[SparseDataset]  # first is sparse anchor; second is complete reference


FIELDS = dict(zip(MINIMAL_AMOUNT_COLUMNS, ('taxable_value', 'combined_tax_override', 'igst', 'cgst', 'sgst', 'cess', 'declared_invoice_value')))
HEADS = ('igst', 'cgst', 'sgst', 'cess')


def _groups(dataset, *, reference):
    groups = defaultdict(list)
    seen = set()
    for row in dataset.rows:
        if row.row_id in seen:
            raise ValueError('Duplicate row_id in sparse dataset.')
        seen.add(row.row_id)
        if not row.gstin.strip() or not normalize_invoice_no(row.invoice_no_raw)[0]:
            raise ValueError('Sparse candidates require a confirmed party GSTIN and document number.')
        amounts = [getattr(row, field) for field in FIELDS.values()]
        if not any(v is not None for v in amounts) or any(v is not None and not isfinite(v) for v in amounts):
            raise ValueError('Sparse candidates require known finite monetary evidence.')
        if reference and row.combined_tax_override is not None and all(getattr(row, h) is not None for h in HEADS) and abs(row.combined_tax_override - sum(getattr(row, h) for h in HEADS)) > .01:
            raise ValueError('Resolve the reference total-tax conflict before sparse comparison.')
        if reference and any(getattr(row, field) is None for field in ('taxable_value', *HEADS)):
            raise ValueError('Sparse reference must contain taxable value and complete tax heads.')
        groups[row.gstin.strip().upper(), row.doc_type].append(row)
    return groups


def _frame(rows):
    return pd.DataFrame([{'GSTIN': r.gstin, 'Party': r.supplier_name, 'Invoice number': r.invoice_no_raw,
                          'Invoice Date': r.invoice_date, 'Document type': r.doc_type,
                          **{col: getattr(r, attr) for col, attr in FIELDS.items()}} for r in rows])


def sparse_candidates(request: SparseRequest):
    if len(request.datasets) != 2:
        raise ValueError('Sparse mode supports exactly two datasets; sparse anchor first, complete reference second.')
    anchor, reference = request.datasets
    if anchor.dataset_id == reference.dataset_id or not anchor.rows or not reference.rows:
        raise ValueError('Two distinct, nonempty sparse datasets are required.')
    if anchor.role == 'satellite' or reference.role == 'anchor':
        raise ValueError('Sparse anchor must be first and the complete reference second.')
    left, right = _groups(anchor, reference=False), _groups(reference, reference=True)
    pairs, ambiguous = [], []
    used_left, used_right = set(), set()
    for key, arows in left.items():
        brows = right.get(key, [])
        if not brows:
            continue
        books = prepare_sparse_register(_frame(arows), label=anchor.dataset_id,
                                        required_columns=(), aliases={}, gstin_column='GSTIN', name_column='Party')
        # Pandas NaT is a date subclass; the existing helper expects a real date or None.
        books['Invoice Date'] = books['Invoice Date'].astype(object).where(books['Invoice Date'].notna(), None)
        # A sum of only some supplied heads is not the total tax. Retain the original individual flags.
        for idx, row in enumerate(arows):
            if row.combined_tax_override is None and any(getattr(row, h) is None for h in HEADS):
                books.at[idx, '_minimal_has_total_tax'] = False
                books.at[idx, 'Total Tax'] = None
        portal = _frame(brows)
        portal['Invoice Date'] = portal['Invoice Date'].astype(object).where(portal['Invoice Date'].notna(), None)
        # Do not use a fabricated reference invoice value; unknown reference values remain unavailable.
        matches, ties = minimal_candidate_pairs(books, portal, {})
        for ai, bi, tier in matches:
            a, b = arows[ai], brows[bi]
            pairs.append({'anchor_row_id': a.row_id, 'reference_row_id': b.row_id, 'native_tier': tier,
                          'review_required': True})
            used_left.add(a.row_id); used_right.add(b.row_id)
        for item in ties:
            ai = item['source_row'] - 2
            ambiguous.append({'anchor_row_id': arows[ai].row_id,
                              'reference_row_ids': [brows[x['portal_index']].row_id for x in item['candidates']]})
    return {'mode': 'sparse_candidates', 'anchor_dataset_id': anchor.dataset_id,
            'reference_dataset_id': reference.dataset_id, 'candidate_pairs': pairs, 'ambiguous': ambiguous,
            'unpaired': {anchor.dataset_id: [r.row_id for r in anchor.rows if r.row_id not in used_left],
                         reference.dataset_id: [r.row_id for r in reference.rows if r.row_id not in used_right]},
            'warning': 'Sparse candidates use the existing minimal-register helper; every link requires human review. Missing fields are not confirmed equal.'}
