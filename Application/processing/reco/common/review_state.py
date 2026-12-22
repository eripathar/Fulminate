from __future__ import annotations

from typing import Callable

import pandas as pd

from .minimal_register import build_minimal_review_state, get_minimal_profile
from .missing_periods import MissingPeriodDownloadPlan
from .review_decisions import resolve_selected_values, selection_policy, tax_basis_selections


def build_books_reco_review_state(
    *,
    books_df: pd.DataFrame,
    missing_period_plan: MissingPeriodDownloadPlan | None,
    allow_missing_periods_default: bool,
    collect_negative_rows: Callable[[pd.DataFrame], list[dict[str, object]]],
    collect_split_groups: Callable[[pd.DataFrame, bool], list[dict[str, object]]],
    collect_tax_basis_rows: Callable[[pd.DataFrame], list[dict[str, object]]] | None = None,
    collect_missing_invoice_rows: Callable[[pd.DataFrame], list[dict[str, object]]] | None = None,
) -> dict[str, object]:
    minimal_state = build_minimal_review_state(books_df)
    if minimal_state:
        return {
            "requires_input": True,
            "allow_missing_periods": bool(allow_missing_periods_default),
            "missing_period_plan": serialize_missing_period_plan(missing_period_plan),
            "negative_rows": [],
            "split_groups_without_date": [],
            "split_groups_with_date": [],
            "order_options": [],
            "default_order_choice": "",
            **minimal_state,
        }
    missing_invoice_rows = collect_missing_invoice_rows(books_df) if collect_missing_invoice_rows else []
    negative_rows = collect_negative_rows(books_df)
    split_without_date = collect_split_groups(books_df, False)
    split_with_date = collect_split_groups(books_df, True) if split_without_date else []
    tax_basis_rows = collect_tax_basis_rows(books_df) if collect_tax_basis_rows else []
    order_options: list[str] = []
    if negative_rows and split_without_date:
        order_options = ["split_first", "negative_first"]
    return {
        "requires_input": bool(missing_period_plan or missing_invoice_rows or negative_rows or split_without_date or tax_basis_rows),
        "allow_missing_periods": bool(allow_missing_periods_default),
        "missing_period_plan": serialize_missing_period_plan(missing_period_plan),
        "missing_invoice_value_rows": missing_invoice_rows,
        "negative_rows": negative_rows,
        "split_groups_without_date": split_without_date,
        "split_groups_with_date": split_with_date,
        "tax_basis_rows": tax_basis_rows,
        "order_options": order_options,
        "default_order_choice": "split_first" if "split_first" in order_options else (order_options[0] if order_options else ""),
    }


def apply_books_reco_review_state(
    books_df: pd.DataFrame,
    review_state: dict[str, object],
    *,
    collect_negative_rows: Callable[[pd.DataFrame], list[dict[str, object]]],
    collect_split_groups: Callable[[pd.DataFrame, bool], list[dict[str, object]]],
    apply_negative_action: Callable[[pd.DataFrame, list[int], str], pd.DataFrame],
    apply_split_aggregation: Callable[..., pd.DataFrame],
    collect_tax_basis_rows: Callable[[pd.DataFrame], list[dict[str, object]]] | None = None,
    apply_tax_basis: Callable[[pd.DataFrame, dict[str, object]], pd.DataFrame] | None = None,
    collect_missing_invoice_rows: Callable[[pd.DataFrame], list[dict[str, object]]] | None = None,
    apply_missing_invoice_action: Callable[[pd.DataFrame, list[int], str], pd.DataFrame] | None = None,
) -> pd.DataFrame:
    if get_minimal_profile(books_df) is not None:
        if not bool(review_state.get("minimal_matching_enabled")):
            raise ValueError("Minimal matching mode was not approved in the prologue.")
        return books_df.copy()
    working_df = books_df.copy()
    missing_invoice_rows = collect_missing_invoice_rows(working_df) if collect_missing_invoice_rows else []
    negative_rows = collect_negative_rows(working_df)
    split_groups_without_date = collect_split_groups(working_df, False)
    tax_basis_rows = collect_tax_basis_rows(working_df) if collect_tax_basis_rows else []
    if not missing_invoice_rows and not negative_rows and not split_groups_without_date and not tax_basis_rows:
        return working_df

    if missing_invoice_rows and apply_missing_invoice_action:
        missing_policy = selection_policy(review_state, "missing_invoice_value")
        missing_row_ids = missing_policy or [
            int(value) for value in resolve_selected_values(
                missing_invoice_rows,
                key="row_id",
                policy=None,
                legacy=list(review_state.get("missing_invoice_value_row_ids") or []),
            )
        ]
        working_df = apply_missing_invoice_action(
            working_df,
            missing_row_ids,
            str(review_state.get("missing_invoice_value_action") or "keep"),
        )

    order_choice = str(review_state.get("order_choice") or review_state.get("default_order_choice") or "negative_first").strip().lower()
    if negative_rows and split_groups_without_date:
        step_order = ["split", "negative"] if order_choice == "split_first" else ["negative", "split"]
    elif split_groups_without_date:
        step_order = ["split"]
    else:
        step_order = ["negative"]

    for step_name in step_order:
        if step_name == "negative":
            current_rows = collect_negative_rows(working_df)
            if not current_rows:
                continue
            action = str(review_state.get("negative_action") or "keep").strip().lower()
            negative_policy = selection_policy(review_state, "negative")
            row_ids = negative_policy or [
                int(value) for value in resolve_selected_values(
                    current_rows,
                    key="row_id",
                    policy=None,
                    legacy=list(review_state.get("negative_row_ids") or []),
                )
            ]
            working_df = apply_negative_action(working_df, row_ids, action)
            continue
        current_groups = collect_split_groups(working_df, False)
        if not current_groups:
            continue
        working_df = apply_split_aggregation(
            working_df,
            (
                str(value) for value in resolve_selected_values(
                    current_groups,
                    key="group_key",
                    policy=selection_policy(review_state, "grouping"),
                    legacy=list(review_state.get("split_selected_group_keys") or []),
                )
            ),
            bool(review_state.get("split_include_invoice_date", False)),
            bool(review_state.get("split_consolidate_taxable_value", True)),
            bool(review_state.get("split_consolidate_taxes", True)),
            bool(review_state.get("split_aggregate_invoice_value", False)),
            _date_selections(review_state),
        )
    if collect_tax_basis_rows and apply_tax_basis:
        unresolved = [
            row for row in collect_tax_basis_rows(working_df)
            if str(tax_basis_selections(review_state).get(
                str(row["row_id"]),
                tax_basis_selections(review_state).get("__default__", ""),
            )).lower()
            not in {"tax_heads", "total_tax"}
        ]
        if unresolved:
            raise ValueError("Choose Total Tax or tax heads for every Total Tax conflict.")
        working_df = apply_tax_basis(working_df, tax_basis_selections(review_state))
    return working_df


def serialize_missing_period_plan(plan: MissingPeriodDownloadPlan | None) -> dict[str, object]:
    if plan is None:
        return {}
    return {
        "periods": list(plan.missing_periods),
        "labels": str(plan.labels or ""),
        "payload": {str(key): [str(value) for value in values] for key, values in dict(plan.payload).items()},
        "return_label": str(plan.return_label or ""),
    }


def _date_selections(review_state: dict[str, object]) -> dict[str, object]:
    selections = dict(review_state.get("split_date_selections") or {})
    default = str(review_state.get("split_date_default") or "").strip().lower()
    if default in {"earliest", "latest"}:
        selections["__default__"] = default
    return selections
