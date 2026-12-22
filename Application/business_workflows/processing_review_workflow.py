"""Present existing purchase review choices to non-UI callers.

Answers use the engine's existing review fields. This module neither chooses
answers nor changes matching, grouping, sign or tax calculations.
"""
from copy import deepcopy
from collections.abc import Mapping

from Application.processing.reco.common.review_decisions import tax_basis_selections

# Existing engine phase IDs, source arrays, wording and accepted answer fields.
_PHASES = {
    "amendment_trace": ("amendment_trace_rows", "Trace original amendment periods or continue without tracing?",
                        {"amendment_trace_action"}),
    "supplier_gstin_mapping": ("supplier_gstin_mapping_rows", "Confirm supplier GSTIN mappings or skip?",
                               {"supplier_gstin_mapping_approvals"}),
    "debit_note_sign": ("debit_note_sign_rows", "How should the document signs be handled?",
                        {"debit_note_sign_action", "debit_note_sign_actions", "debit_note_sign_row_ids", "debit_note_sign_selection"}),
    "negative": ("negative_rows", "Mark selected negative rows as credit notes or keep them?",
                 {"negative_action", "negative_row_ids", "negative_selection"}),
    "grouping": ("split_groups_without_date", "Combine selected invoice rows or keep them separate?",
                 {"grouping_selection", "split_selected_group_keys", "split_date_selections", "split_date_default",
                  "split_include_invoice_date", "split_consolidate_taxable_value", "split_consolidate_taxes",
                  "split_aggregate_invoice_value", "order_choice"}),
    "missing_invoice_value": ("missing_invoice_value_rows", "Compute missing invoice values for selected rows or keep them?",
                              {"missing_invoice_value_action", "missing_invoice_value_row_ids", "missing_invoice_value_selection"}),
    "tax_basis": ("tax_basis_rows", "Use tax heads or Total Tax for the conflicting rows?",
                  {"tax_basis_default", "tax_basis_overrides", "tax_basis_selections"}),
    "minimal_matching": ("minimal_ambiguous_groups", "Continue reconciliation using the available purchase register columns?",
                         {"minimal_matching_enabled"}),
}
_SKIP = {
    "amendment_trace": {"amendment_trace_action": "continue_untraced"},
    "supplier_gstin_mapping": {"supplier_gstin_mapping_approvals": {}},
    "debit_note_sign": {"debit_note_sign_action": "keep", "debit_note_sign_actions": {}, "debit_note_sign_row_ids": [],
                        "debit_note_sign_selection": {"mode": "none"}},
    "negative": {"negative_action": "keep", "negative_row_ids": [], "negative_selection": {"mode": "none"}},
    "grouping": {"split_selected_group_keys": [], "grouping_selection": {"mode": "none"}},
    "missing_invoice_value": {"missing_invoice_value_action": "keep", "missing_invoice_value_row_ids": [],
                              "missing_invoice_value_selection": {"mode": "none"}},
}
_ANSWER_OPTIONS = {
    "amendment_trace": {"amendment_trace_action": ["trace_amendments", "continue_untraced"]},
    "supplier_gstin_mapping": {"supplier_gstin_mapping_approvals": "Map each books_supplier_key to its candidate_ref from the review page."},
    "debit_note_sign": {"debit_note_sign_action": ["normalize_document_sign"],
                        "debit_note_sign_actions": "Map individual row IDs to convert_to_credit_note or make_positive_debit_note."},
    "negative": {"negative_action": ["mark_credit_notes"]},
    "grouping": {"grouping_selection": "Select all, provide review group IDs in include, or use a predicate.",
                 "predicate": ["same_date", "same_invoice_value", "same_date_and_invoice_value"],
                 "split_date_default": ["earliest", "latest"],
                 "split_date_selections": "Map each selected group ID to earliest, latest, available, or blank where applicable."},
    "missing_invoice_value": {"missing_invoice_value_action": ["compute"]},
    "tax_basis": {"tax_basis_default": ["tax_heads", "total_tax"]},
    "minimal_matching": {"minimal_matching_enabled": [True]},
}
# Shape examples only. Callers still ask the user which choice applies.
_ANSWER_EXAMPLES = {
    "amendment_trace": {"trace": {"action": "apply", "values": {"amendment_trace_action": "trace_amendments"}}},
    "supplier_gstin_mapping": {"map": {"action": "apply", "values": {
        "supplier_gstin_mapping_approvals": {"BOOKS_SUPPLIER_KEY": "LISTED_CANDIDATE"}}}},
    "debit_note_sign": {"normalize_all": {"action": "apply", "values": {
        "debit_note_sign_action": "normalize_document_sign", "debit_note_sign_selection": {"mode": "all"}}}},
    "negative": {
        "mark_all": {"action": "apply", "values": {"negative_action": "mark_credit_notes", "negative_selection": {"mode": "all"}}},
        "mark_listed_rows": {"action": "apply", "values": {"negative_action": "mark_credit_notes", "negative_row_ids": ["ROW_ID"]}},
    },
    "grouping": {"combine_all": {"action": "apply", "values": {"grouping_selection": {"mode": "all"}}}},
    "missing_invoice_value": {"compute_all": {"action": "apply", "values": {
        "missing_invoice_value_action": "compute", "missing_invoice_value_selection": {"mode": "all"}}}},
    "tax_basis": {"tax_heads_for_all": {"action": "apply", "values": {"tax_basis_default": "tax_heads"}}},
    "minimal_matching": {"continue": {"action": "apply", "values": {"minimal_matching_enabled": True}}},
}
_ANSWER_SHAPE = '{"action": CHOICE, "values": {FIELD: VALUE}}'
_GROUPING_BOOLEAN_FIELDS = (
    "split_include_invoice_date", "split_consolidate_taxable_value",
    "split_consolidate_taxes", "split_aggregate_invoice_value",
)


def purchase_questions(review: Mapping, *, files_only: bool = False) -> dict[str, dict]:
    manifests = {item["phase_id"]: item for item in review.get("review_phases", ())}
    questions = {}
    for phase, (source, question, fields) in _PHASES.items():
        manifest = manifests.get(phase, {})
        count = int(manifest.get("total_count", 0)) or len(review.get(source) or [])
        if phase == "minimal_matching" and review.get("minimal_matching_required"):
            count = max(count, 1)
        if not count:
            continue
        questions[phase] = {
            "question": question, "count": count, "scope": manifest.get("scope", "books"),
            "choices": ["apply", "skip"] if phase in _SKIP else ["apply"],
            "answer_fields": sorted(fields),
            "answer_options": _ANSWER_OPTIONS[phase],
            "answer_examples": {**_ANSWER_EXAMPLES[phase], **({"skip": {"action": "skip"}} if phase in _SKIP else {})},
        }
        if files_only and phase == "supplier_gstin_mapping":
            questions[phase]["answer_options"] = {
                "supplier_gstin_mapping_approvals": "Map each books supplier key to a GSTIN from its listed candidates."
            }
        if phase == "missing_invoice_value" and files_only:
            questions[phase]["answer_examples"] = {
                "compute_all": {"action": "apply", "values": {
                    "missing_invoice_value_action": "compute",
                    "missing_invoice_value_selection": {"mode": "all"},
                }},
                "keep": {"action": "skip"},
            }
    if review.get("missing_period_plan"):
        questions["missing_periods"] = {
            "question": "Supply the missing returns, or explicitly continue with available periods?",
            "choices": ["continue_partial"], "missing": review["missing_period_plan"],
            "instruction": ("Add the missing source files and rerun."
                            if files_only else "Check list_returns first. If 2B is missing, use fetch_returns for the missing periods. Once available, reply with action recheck_returns on this task."),
        }
    return questions


def purchase_question_rows(review: Mapping, phase: str) -> list:
    """Return the engine rows for one business question."""
    descriptor = _PHASES.get(phase)
    return list(review.get(descriptor[0]) or []) if descriptor else []


def purchase_question_page(review: Mapping, phase: str, page: int, *, group_id: int | None = None) -> tuple[list[dict], bool]:
    """Page over ordinary review rows and individual grouped members."""
    page_size = 20
    offset = (page - 1) * page_size
    end = offset + page_size
    position = 0
    shown = []
    for row in purchase_question_rows(review, phase):
        if group_id is not None and row.get("first_row_id") != group_id:
            continue
        members = row.get("members") if phase == "grouping" else None
        next_position = position + (len(members) if members else 1)
        if offset < next_position and position < end:
            if members:
                start = max(0, offset - position)
                stop = min(len(members), end - position)
                dates = row.get("available_dates", [])
                shown.append({
                    **row,
                    "members": members[start:stop],
                    "row_ids": row["row_ids"][start:stop],
                    "available_dates": dates if len(dates) <= page_size else [dates[0], dates[-1]],
                    "available_date_count": len(dates),
                    "member_offset": start,
                    "member_count": stop - start,
                    "total_member_count": len(members),
                    "more_members": stop < len(members),
                })
            else:
                shown.append(row)
        position = next_position
        if position > end:
            return shown, True
    return shown, False


def apply_purchase_answers(
    review: Mapping, answers: Mapping, *, answer_errors: dict[str, str] | None = None,
) -> tuple[dict, dict]:
    """Apply explicit choices and optionally collect errors for a corrected review."""
    state = deepcopy(dict(review))
    pending = purchase_questions(review)
    for phase, answer in answers.items():
        try:
            if phase not in pending:
                raise ValueError("An answer does not match an outstanding review question.")
            state.update(deepcopy(_answer_changes(review, phase, pending[phase], answer)))
        except ValueError as exc:
            if answer_errors is None:
                raise
            answer_errors[phase] = str(exc)
        else:
            pending.pop(phase)
    return state, pending


def _answer_changes(review, phase, question, answer):
    fields = _PHASES[phase][2] if phase in _PHASES else set()
    if not isinstance(answer, Mapping):
        raise ValueError(f'Use {_ANSWER_SHAPE} for each answer.')
    extra = sorted(str(key) for key in set(answer) - {"action", "values"})
    if extra:
        misplaced = [key for key in extra if key in fields]
        if misplaced:
            raise ValueError(f'Put {", ".join(misplaced)} inside "values": {_ANSWER_SHAPE}.')
        raise ValueError(f'Unknown answer keys: {", ".join(extra)}. Use {_ANSWER_SHAPE}.')
    action = answer.get("action")
    if action not in question["choices"]:
        raise ValueError(f'Choose one of the available review actions: {", ".join(map(str, question["choices"]))}.')
    if action in ("skip", "continue_partial"):
        if "values" in answer and answer["values"] != {}:
            raise ValueError("This action does not accept changes to review values.")
        return {"allow_missing_periods": True} if phase == "missing_periods" else _SKIP[phase]
    values = answer.get("values")
    if not isinstance(values, Mapping) or not values:
        raise ValueError(f'Put this question\'s answer fields inside "values": {_ANSWER_SHAPE}.')
    unknown = sorted(str(key) for key in set(values) - fields)
    if unknown:
        raise ValueError(f'Unknown answer fields: {", ".join(unknown)}. Use: {", ".join(sorted(fields))}.')
    _validate_values(phase, values, purchase_question_rows(review, phase))
    if phase == "minimal_matching" and values.get("minimal_matching_enabled") is not True:
        raise ValueError("Confirm whether to reconcile using the available columns.")
    return values


def _validate_values(phase, values, rows):
    if phase == "supplier_gstin_mapping":
        approvals = values.get("supplier_gstin_mapping_approvals")
        if not isinstance(approvals, Mapping) or not approvals:
            raise ValueError("Select at least one supplier mapping or skip.")
        if any(not isinstance(key, str) or not key or not isinstance(gstin, str) or not gstin
               for key, gstin in approvals.items()):
            raise ValueError("Choose a listed GSTIN candidate for each supplier.")
        if rows:
            candidates = {
                row["books_supplier_key"]: {candidate["gstin"] for candidate in row["candidates"]}
                for row in rows
            }
            if any(gstin.upper() not in candidates.get(key, ()) for key, gstin in approvals.items()):
                raise ValueError("Choose a listed GSTIN candidate for each supplier.")
    if phase == "debit_note_sign":
        per_row = values.get("debit_note_sign_actions", {})
        action = values.get("debit_note_sign_action")
        if (not isinstance(per_row, Mapping)
                or any(not str(key).isdigit() or value not in ("convert_to_credit_note", "make_positive_debit_note")
                       for key, value in per_row.items())
                or ("debit_note_sign_action" in values and action != "normalize_document_sign")
                or (not per_row and action != "normalize_document_sign")):
            raise ValueError("Choose how to normalize the selected document signs.")
    actions = {
        "amendment_trace": ("amendment_trace_action", {"trace_amendments", "continue_untraced"}),
        "negative": ("negative_action", {"mark_credit_notes"}),
        "missing_invoice_value": ("missing_invoice_value_action", {"compute"}),
    }
    if phase in actions:
        field, allowed = actions[phase]
        if not isinstance(values.get(field), str) or values[field] not in allowed:
            raise ValueError("Choose a supported review action.")
    selection_fields = {
        "negative": ("negative_selection", "negative_row_ids"),
        "grouping": ("grouping_selection", "split_selected_group_keys"),
        "missing_invoice_value": ("missing_invoice_value_selection", "missing_invoice_value_row_ids"),
        "debit_note_sign": ("debit_note_sign_selection", "debit_note_sign_row_ids"),
    }
    if phase in selection_fields:
        field, legacy = selection_fields[phase]
        selection = values.get(field)
        legacy_ids = values.get(legacy, [])
        if not isinstance(legacy_ids, list):
            raise ValueError("Supply selected row or group IDs as a list.")
        if field in values:
            if not isinstance(selection, Mapping) or set(selection) - {"mode", "predicate", "include", "exclude"}:
                raise ValueError("Supply a valid review selection.")
            mode = selection.get("mode")
            if mode not in ("none", "all", "predicate") or (
                mode == "predicate" and (phase != "grouping" or selection.get("predicate") not in
                                         ("same_date", "same_invoice_value", "same_date_and_invoice_value"))
            ):
                raise ValueError("Choose a supported selection mode.")
            if "predicate" in selection and mode != "predicate":
                raise ValueError("A selection predicate requires predicate mode.")
            for key in ("include", "exclude"):
                if not isinstance(selection.get(key, []), list):
                    raise ValueError("Supply selected row or group IDs as a list.")
        elif not legacy_ids:
            if not (phase == "debit_note_sign" and values.get("debit_note_sign_actions")):
                raise ValueError("Select the rows or groups to apply this decision to.")
        ids = list(legacy_ids)
        if selection is not None:
            ids.extend(selection.get("include", []))
            ids.extend(selection.get("exclude", []))
        if phase == "debit_note_sign":
            ids.extend(values.get("debit_note_sign_actions", {}))
        if phase == "grouping":
            ids.extend(_validate_grouping_fields(values))
        key = "group_key" if phase == "grouping" else "row_id"
        _validate_review_ids(ids, rows, key)
    if phase == "tax_basis":
        choices = ("tax_heads", "total_tax")
        default = values.get("tax_basis_default", "")
        selections = [values.get(key, {}) for key in ("tax_basis_selections", "tax_basis_overrides")]
        if (default not in ("", *choices) or not (default or any(selections))
                or any(not isinstance(item, Mapping) or any(v not in choices for v in item.values()) for item in selections)):
            raise ValueError("Choose tax heads or Total Tax for the conflicting rows.")

        for selection in selections:
            _validate_review_ids((key for key in selection if key != "__default__"), rows, "row_id")
        chosen = tax_basis_selections(values)
        if any(str(row["row_id"]) not in chosen for row in rows if "row_id" in row) and "__default__" not in chosen:
            raise ValueError("Choose a tax basis for every listed row, or choose one basis for all rows.")


def _validate_grouping_fields(values):
    for field in _GROUPING_BOOLEAN_FIELDS:
        if field in values and type(values[field]) is not bool:
            raise ValueError(f"{field} must be true or false.")
    if values.get("split_date_default", "") not in ("", "earliest", "latest"):
        raise ValueError("Choose earliest or latest for the default retained invoice date.")
    if values.get("order_choice", "") not in ("", "split_first", "negative_first"):
        raise ValueError("Choose split_first or negative_first for the review order.")
    dates = values.get("split_date_selections", {})
    if not isinstance(dates, Mapping) or any(date not in ("earliest", "latest", "available", "blank") for date in dates.values()):
        raise ValueError("Map group IDs to a listed retained invoice date choice.")
    return dates


def _validate_review_ids(ids, rows, field):
    # App tasks can carry a phase manifest with rows in a separate snapshot.
    allowed = {str(row[field]) for row in rows if field in row}
    for item in ids:
        if type(item) not in (int, str) or not str(item).strip() or (rows and str(item) not in allowed):
            raise ValueError("Select only row or group IDs offered for this question.")
