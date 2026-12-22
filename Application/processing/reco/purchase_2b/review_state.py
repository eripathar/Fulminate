from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from Application.processing.reco.common.minimal_register import build_minimal_review_state, get_minimal_profile
from Application.processing.reco.common.review_decisions import (
    resolve_selected_values,
    selection_policy,
    tax_basis_selections,
    tax_basis_value,
)

from .adapter import serialize_missing_period_plan
from .purchaseprologue import (
    apply_missing_invoice_value_action,
    apply_debit_note_sign_action,
    apply_negative_rows_action,
    apply_split_invoice_aggregation,
    collect_missing_invoice_value_rows,
    collect_tax_basis_conflict_rows,
    apply_tax_basis_review,
    collect_negative_amount_rows,
    collect_debit_note_sign_rows,
    collect_split_invoice_groups,
    normalize_purchase_register_credit_notes,
)
from .supplier_gstin_mapping import (
    apply_approved_supplier_gstin_mappings,
    collect_supplier_gstin_mapping_rows,
    default_supplier_gstin_approvals,
)


@dataclass(frozen=True)
class PurchaseReviewFindings:
    debit_note_sign_rows: list[dict[str, object]]
    missing_invoice_value_rows: list[dict[str, object]]
    negative_rows: list[dict[str, object]]
    split_groups_without_date: list[dict[str, object]]
    split_groups_with_date: list[dict[str, object]]
    tax_basis_rows: list[dict[str, object]]
    supplier_gstin_mapping_rows: list[dict[str, object]]


def collect_purchase_review_findings(
    purchase_df: pd.DataFrame,
    *,
    include_split_with_date: bool,
    input_origin: str = "purchase_register",
    two_b_rows: list[dict[str, object]] | None = None,
    include_supplier_gstin_mapping: bool = True,
) -> PurchaseReviewFindings:
    if get_minimal_profile(purchase_df) is not None:
        return PurchaseReviewFindings([], [], [], [], [], [], [])
    missing_invoice_value_rows = collect_missing_invoice_value_rows(purchase_df)
    debit_note_sign_rows = collect_debit_note_sign_rows(purchase_df, input_origin=input_origin)
    negative_rows = [
        row for row in collect_negative_amount_rows(purchase_df)
        if str(row.get("document_type") or "").strip().upper() != "DEBIT NOTE"
    ]
    split_groups_without_date = collect_split_invoice_groups(purchase_df, include_invoice_date=False, check_supplier_gstin=True)
    split_groups_with_date = (
        collect_split_invoice_groups(purchase_df, include_invoice_date=True, check_supplier_gstin=True)
        if include_split_with_date and split_groups_without_date
        else []
    )
    tax_basis_rows = collect_tax_basis_conflict_rows(purchase_df)
    supplier_gstin_mapping_rows = (
        collect_supplier_gstin_mapping_rows(purchase_df, two_b_rows, tally_source=input_origin == "tally")
        if include_supplier_gstin_mapping else []
    )
    return PurchaseReviewFindings(
        debit_note_sign_rows=debit_note_sign_rows,
        missing_invoice_value_rows=missing_invoice_value_rows,
        negative_rows=negative_rows,
        split_groups_without_date=split_groups_without_date,
        split_groups_with_date=split_groups_with_date,
        tax_basis_rows=tax_basis_rows,
        supplier_gstin_mapping_rows=supplier_gstin_mapping_rows,
    )


def build_purchase_review_state(
    *,
    purchase_df: pd.DataFrame,
    missing_period_plan,
    allow_missing_periods_default: bool,
    input_origin: str = "purchase_register",
    two_b_rows: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    if input_origin == "purchase_register":
        purchase_df = normalize_purchase_register_credit_notes(purchase_df)
    findings = collect_purchase_review_findings(
        purchase_df, include_split_with_date=True, input_origin=input_origin, two_b_rows=two_b_rows,
    )
    state = _build_review_state_from_findings(
        findings=findings,
        missing_period_plan=missing_period_plan,
        allow_missing_periods_default=allow_missing_periods_default,
        input_origin=input_origin,
    )
    minimal_state = build_minimal_review_state(purchase_df)
    state.update(minimal_state)
    state["requires_input"] = bool(state["requires_input"] or minimal_state)
    return state


def apply_purchase_review_state(
    purchase_df: pd.DataFrame,
    review_state: dict[str, object],
    *,
    input_origin: str = "purchase_register",
    two_b_rows: list[dict[str, object]] | None = None,
) -> pd.DataFrame:
    profile = get_minimal_profile(purchase_df)
    if profile is not None:
        if not bool(review_state.get("minimal_matching_enabled")):
            raise ValueError("Minimal matching mode was not approved in the prologue.")
        return purchase_df.copy()
    working_df = purchase_df.copy()
    if input_origin == "purchase_register":
        working_df = normalize_purchase_register_credit_notes(working_df)
    findings = collect_purchase_review_findings(
        working_df,
        include_split_with_date=False,
        input_origin=input_origin,
        two_b_rows=two_b_rows,
        include_supplier_gstin_mapping=bool(review_state.get("supplier_gstin_mapping_approvals")),
    )
    if not _requires_review(findings):
        return _apply_supplier_gstin_mapping(working_df, review_state, two_b_rows)

    missing_invoice_action = str(review_state.get("missing_invoice_value_action") or "keep").strip().lower()
    missing_policy = selection_policy(review_state, "missing_invoice_value")
    missing_invoice_row_ids = missing_policy or [
        int(value) for value in resolve_selected_values(
            findings.missing_invoice_value_rows,
            key="row_id",
            policy=None,
            legacy=list(review_state.get("missing_invoice_value_row_ids") or []),
        )
    ]
    working_df = apply_missing_invoice_value_action(
        working_df,
        row_ids=missing_invoice_row_ids,
        action=missing_invoice_action,
    )

    if findings.debit_note_sign_rows:
        debit_note_policy = selection_policy(review_state, "debit_note_sign")
        debit_note_row_ids = debit_note_policy or [
            int(value) for value in resolve_selected_values(
                collect_debit_note_sign_rows(working_df, input_origin=input_origin),
                key="row_id",
                policy=None,
                legacy=list(review_state.get("debit_note_sign_row_ids") or []),
            )
        ]
        actions = {str(key): str(value).strip().lower() for key, value in dict(review_state.get("debit_note_sign_actions") or {}).items()}
        if input_origin == "purchase_register" and actions:
            for action in ("convert_to_credit_note", "make_positive_debit_note"):
                row_ids = [int(row_id) for row_id, choice in actions.items() if choice == action]
                working_df = apply_debit_note_sign_action(working_df, row_ids=row_ids, action=action, input_origin=input_origin)
        else:
            working_df = apply_debit_note_sign_action(
                working_df,
                row_ids=debit_note_row_ids,
                action=str(review_state.get("debit_note_sign_action") or "keep").strip().lower(),
                input_origin=input_origin,
            )

    order_choice = str(review_state.get("order_choice") or review_state.get("default_order_choice") or "negative_first").strip().lower()
    if findings.negative_rows and findings.split_groups_without_date:
        step_order = ["split", "negative"] if order_choice == "split_first" else ["negative", "split"]
    elif findings.split_groups_without_date:
        step_order = ["split"]
    else:
        step_order = ["negative"]

    grouping_source_is_current = True
    for step_name in step_order:
        if step_name == "negative":
            if not findings.negative_rows:
                continue
            action = str(review_state.get("negative_action") or "keep").strip().lower()
            negative_policy = selection_policy(review_state, "negative")
            row_ids = negative_policy or [
                int(value) for value in resolve_selected_values(
                    collect_negative_amount_rows(working_df),
                    key="row_id",
                    policy=None,
                    legacy=list(review_state.get("negative_row_ids") or []),
                )
            ]
            working_df = apply_negative_rows_action(working_df, row_ids=row_ids, action=action)
            findings = PurchaseReviewFindings(
                debit_note_sign_rows=findings.debit_note_sign_rows,
                missing_invoice_value_rows=findings.missing_invoice_value_rows,
                negative_rows=[
                    row for row in collect_negative_amount_rows(working_df)
                    if str(row.get("document_type") or "").strip().upper() != "DEBIT NOTE"
                ],
                split_groups_without_date=findings.split_groups_without_date,
                split_groups_with_date=[],
                tax_basis_rows=collect_tax_basis_conflict_rows(working_df),
                supplier_gstin_mapping_rows=findings.supplier_gstin_mapping_rows,
            )
            grouping_source_is_current = False
            continue
        if not findings.split_groups_without_date:
            continue
        working_df = apply_split_invoice_aggregation(
            working_df,
            selected_group_keys=(
                str(value) for value in resolve_selected_values(
                    findings.split_groups_without_date,
                    key="group_key",
                    policy=selection_policy(review_state, "grouping"),
                    legacy=list(review_state.get("split_selected_group_keys") or []),
                )
            ),
            include_invoice_date=bool(review_state.get("split_include_invoice_date", False)),
            aggregate_taxable_value=bool(review_state.get("split_consolidate_taxable_value", True)),
            aggregate_taxes=bool(review_state.get("split_consolidate_taxes", True)),
            aggregate_invoice_value=bool(review_state.get("split_aggregate_invoice_value", False)),
            date_selections=_date_selections(review_state),
            precomputed_groups=findings.split_groups_without_date if grouping_source_is_current else collect_split_invoice_groups(
                working_df, include_invoice_date=bool(review_state.get("split_include_invoice_date", False)), check_supplier_gstin=True,
            ),
        )
        findings = PurchaseReviewFindings(
            debit_note_sign_rows=findings.debit_note_sign_rows,
            missing_invoice_value_rows=findings.missing_invoice_value_rows,
            negative_rows=findings.negative_rows,
            split_groups_without_date=[],
            split_groups_with_date=[],
            tax_basis_rows=collect_tax_basis_conflict_rows(working_df),
            supplier_gstin_mapping_rows=findings.supplier_gstin_mapping_rows,
        )
    final_tax_rows = collect_tax_basis_conflict_rows(working_df)
    selections = tax_basis_selections(review_state)
    unresolved = [
        row for row in final_tax_rows
        if tax_basis_value(review_state, row["row_id"]) not in {"tax_heads", "total_tax"}
        and str(selections.get(str(row["row_id"]), selections.get("__default__", ""))).lower()
        not in {"tax_heads", "total_tax"}
    ]
    if unresolved:
        raise ValueError("Choose Total Tax or tax heads for every Total Tax conflict.")
    return _apply_supplier_gstin_mapping(apply_tax_basis_review(working_df, selections), review_state, two_b_rows)


def _build_review_state_from_findings(
    *,
    findings: PurchaseReviewFindings,
    missing_period_plan,
    allow_missing_periods_default: bool,
    input_origin: str,
) -> dict[str, object]:
    order_options: list[str] = []
    if findings.negative_rows and findings.split_groups_without_date:
        order_options = ["split_first", "negative_first"]
    return {
        "requires_input": bool(
            missing_period_plan
            or findings.missing_invoice_value_rows
            or findings.debit_note_sign_rows
            or findings.negative_rows
            or findings.split_groups_without_date
            or findings.tax_basis_rows
            or findings.supplier_gstin_mapping_rows
        ),
        "allow_missing_periods": bool(allow_missing_periods_default),
        "missing_period_plan": serialize_missing_period_plan(missing_period_plan),
        "missing_invoice_value_rows": findings.missing_invoice_value_rows,
        "debit_note_sign_rows": findings.debit_note_sign_rows,
        "document_sign_mode": input_origin,
        "negative_rows": findings.negative_rows,
        "split_groups_without_date": findings.split_groups_without_date,
        "split_groups_with_date": findings.split_groups_with_date,
        "tax_basis_rows": findings.tax_basis_rows,
        "supplier_gstin_mapping_rows": findings.supplier_gstin_mapping_rows,
        "supplier_gstin_mapping_default_approvals": default_supplier_gstin_approvals(findings.supplier_gstin_mapping_rows),
        "order_options": order_options,
        "default_order_choice": "split_first" if "split_first" in order_options else (order_options[0] if order_options else ""),
    }


def _requires_review(findings: PurchaseReviewFindings) -> bool:
    return bool(
        findings.missing_invoice_value_rows
        or findings.debit_note_sign_rows
        or findings.negative_rows
        or findings.split_groups_without_date
        or findings.tax_basis_rows
        or findings.supplier_gstin_mapping_rows
    )


def _date_selections(review_state: dict[str, object]) -> dict[str, object]:
    selections = dict(review_state.get("split_date_selections") or {})
    default = str(review_state.get("split_date_default") or "").strip().lower()
    if default in {"earliest", "latest"}:
        selections["__default__"] = default
    return selections


def _apply_supplier_gstin_mapping(
    purchase_df: pd.DataFrame,
    review_state: dict[str, object],
    two_b_rows: list[dict[str, object]] | None,
) -> pd.DataFrame:
    enriched, outcome = apply_approved_supplier_gstin_mappings(
        purchase_df,
        two_b_rows,
        dict(review_state.get("supplier_gstin_mapping_approvals") or {}),
    )
    enriched.attrs["supplier_gstin_mapping_application"] = outcome
    return enriched


__all__ = [
    "PurchaseReviewFindings",
    "apply_purchase_review_state",
    "build_purchase_review_state",
    "collect_purchase_review_findings",
]
