"""Run local Purchase Reco and generate register templates."""
from __future__ import annotations

from argparse import SUPPRESS
from contextlib import ExitStack, redirect_stdout, suppress
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from Application.processing.source_files.xlsx_workbook import publish_new_workbook as _publish_workbook


_TEMPLATE_FILENAMES = {
    "purchase": "Purchase_Register_Template.xlsx",
    "sales": "Sales_Register_Template.xlsx",
    "random": "Random_Reco_Template.xlsx",
}


def add_template_command(commands, *, as_json=False):
    parser = commands.add_parser("template", help="Create a blank Excel register template.")
    parser.add_argument("--json", action="store_true", default=as_json, help="Return one JSON result.")
    parser.set_defaults(handler=_list_templates)
    types = parser.add_subparsers()
    for kind, filename in _TEMPLATE_FILENAMES.items():
        template = types.add_parser(kind, help=f"Generate the {kind} template.")
        template.add_argument("--out", type=Path, default=Path(filename),
                              help=f"New .xlsx path in an existing folder. Default: {filename}")
        template.add_argument("--json", action="store_true", default=SUPPRESS, help="Return one JSON result.")
        template.set_defaults(handler=_write_template, template_type=kind)


def _list_templates(args):
    if args.json:
        print(json.dumps({"status": "completed", "types": list(_TEMPLATE_FILENAMES)}))
    else:
        print("Available template types:", ", ".join(_TEMPLATE_FILENAMES))
    return 0


def _write_template(args):
    from Application.processing.reco.common.register_import import (
        PURCHASE_REGISTER_IMPORT, RANDOM_REGISTER_IMPORT, SALES_REGISTER_IMPORT, generate_register_template,
    )

    specs = {
        "purchase": PURCHASE_REGISTER_IMPORT,
        "sales": SALES_REGISTER_IMPORT,
        "random": RANDOM_REGISTER_IMPORT,
    }
    destination = args.out.absolute()
    try:
        if destination.suffix.lower() != ".xlsx" or not destination.parent.is_dir():
            raise ValueError("Choose an .xlsx output in an existing directory.")
        if os.path.lexists(destination):
            raise FileExistsError(destination)
        with TemporaryDirectory(prefix=".fulminate-template-", dir=destination.parent) as output_dir:
            staged = generate_register_template(Path(output_dir) / destination.name, specs[args.template_type])
            _publish_workbook(staged, destination)
    except FileExistsError:
        code, message = "INPUT_ERROR", "The output file already exists. Choose another path."
    except ValueError as exc:
        code, message = "INPUT_ERROR", str(exc)
    except OSError:
        code, message = "IO_ERROR", "Could not save the template. Check the path and file access."
    else:
        print(json.dumps({"status": "completed", "output": str(destination)}) if args.json else destination)
        return 0
    if args.json:
        print(json.dumps({"status": "error", "code": code, "message": message}))
    else:
        print(message, file=sys.stderr)
    return 1


def add_arguments(parser):
    parser.add_argument("--period", action="append", required=True, metavar="MMYYYY",
                        help="Month to reconcile. Repeat for each selected month.")
    _add_register_arguments(parser)
    parser.add_argument("--tally-creditnotes", type=Path,
                        help="Separate Tally credit/debit note Voucher Register.")
    parser.add_argument("--tally-b2b-sheet", help="Choose the Tally B2B worksheet.")
    parser.add_argument("--tally-cdn-sheet", help="Choose the Tally credit/debit note worksheet.")
    parser.add_argument("--tally-cdn-header-row", type=int,
                        help="Override the 1-based header row of the Tally credit/debit note register.")
    parser.add_argument("--tally-cdn-mapping", type=Path,
                        help="JSON object mapping Tally credit/debit note fields to 1-based columns.")
    parser.add_argument("--two-b", type=Path, action="append", required=True,
                        help="GSTR-2B JSON file. Repeat for additional files and supply all parts of each return.")
    parser.add_argument("--out", "-o", type=Path,
                        help="New .xlsx path in an existing folder. Existing files are never overwritten.")
    parser.add_argument("--prepare-only", action="store_true", help="Prepare inputs and review without writing a workbook.")
    parser.add_argument("--quiet", action="store_true", help="Suppress reconciliation progress on stderr.")
    parser.add_argument("--settings", type=Path, help="JSON file with optional Purchase-vs-2B settings overrides.")
    parser.add_argument("--answers", type=Path,
                        help="Reviewed answer_template JSON with the original input_fingerprint.")
    parser.add_argument("--review-page", type=int, default=1, help="Review rows or group members, 20 per question per page.")
    parser.add_argument("--review-question", help="Page one question, or use grouping/FIRST_ROW_ID to page one group.")
    parser.add_argument("--json", action="store_true",
                        help="Return one JSON result. Exit 0: complete, 1: error, 2: invalid arguments, "
                             "3: review required, 130: cancelled.")


def _add_register_arguments(parser):
    parser.add_argument("--workbook", type=Path, required=True, help="Purchase register workbook or CSV file.")
    parser.add_argument("--sheet", help="Override the detected purchase register worksheet.")
    parser.add_argument("--header-row", type=int, help="Override the 1-based header row.")
    parser.add_argument("--first-data-row", type=int, help="Override the 1-based first data row.")
    parser.add_argument("--mapping", type=Path, help="JSON object mapping register fields to 1-based columns. "
                        "For a Tally Voucher Register, maps its B2B register's fields the same way.")


def add_reco_commands(commands, *, as_json=False):
    operations = commands.add_parser("reco", help="Reconcile supplied GST files").add_subparsers(required=True)
    purchase = operations.add_parser("purchase-2b", help="Compare a purchase register with GSTR-2B")
    add_arguments(purchase)
    purchase.set_defaults(handler=execute, local_purchase_reco=True, json=as_json, reco_operation="purchase-2b")
    inspect = operations.add_parser("inspect", help="Inspect a purchase register's worksheet, header and columns")
    _add_register_arguments(inspect)
    settings = operations.add_parser("settings", help="Show standalone Purchase Reco settings and defaults")
    for parser, operation in ((inspect, "inspect"), (settings, "settings")):
        parser.add_argument("--json", action="store_true", help="Return one JSON result.")
        parser.set_defaults(handler=execute, local_purchase_reco=True, json=as_json, reco_operation=operation)
    from cli.reco_share import add_share_command

    add_share_command(operations)
    operations.add_parser("match", help="Match prepared JSON documents (routed before parsing; see reco match --help)")


def _inspect(args):
    from Application.business_workflows.purchase_reco_input import find_tally_register_sheet, inspect_register
    from Application.processing.reco.purchase_2b.tally_vouchers import inspect_tally_columns

    mapping = _object(args.mapping, "--mapping") if args.mapping else None
    tally_sheet, _ = find_tally_register_sheet(args.workbook, sheet_name=args.sheet, allow_changed_headers=True)
    if tally_sheet:
        if args.first_data_row is not None:
            raise ValueError("Tally Voucher Registers find their own data rows; omit --first-data-row.")
        columns = inspect_tally_columns(args.workbook, tally_sheet, header_row=args.header_row, column_mapping=mapping)
        return {"status": "completed", "register_type": "tally", **columns,
                **({"next_step": _TALLY_MAPPING_STEP} if columns["missing_fields"] else {})}, 0
    return {"status": "completed", "register_type": "purchase_register", **inspect_register(
        args.workbook, sheet_name=args.sheet, header_row=args.header_row, data_start_row=args.first_data_row,
        column_mapping=mapping,
    )}, 0


_TALLY_MAPPING_STEP = ('Write a JSON object mapping each missing field to its column number from headers, for example '
                       '{"Supplier GSTIN": 3, "Invoice number": 5}, and rerun with --mapping FILE '
                       '(--tally-cdn-mapping FILE for the credit/debit note register). Add --header-row if the header row is wrong.')


def _settings():
    from Application.processing.reco.common.two_way_reco_settings_store import get_two_way_reco_setup_payload

    defaults, ignore_reverse_charge = _load_settings(None)
    unavailable = {"purchase_sysgen_validation_source"}
    setup = get_two_way_reco_setup_payload({}, "purchase_vs_2b")
    settings = {key: {"default": value, "type": type(value).__name__, "description": key.replace("_", " ")}
                for key, value in defaults.items() if key not in unavailable}

    def add_schema_fields(value):
        if isinstance(value, list):
            for item in value:
                add_schema_fields(item)
        elif isinstance(value, dict):
            key = value.get("id")
            if key in settings:
                settings[key]["description"] = value.get("description") or value.get("label") or settings[key]["description"]
                if "options" in value:
                    settings[key]["options"] = value["options"]
            for item in value.values():
                add_schema_fields(item)

    add_schema_fields(setup["ui_schema"])
    return {"status": "completed", "settings": settings, "effective_settings": defaults,
            "unavailable_settings": sorted(unavailable),
            "tally_import_settings": {"ignore_reverse_charge": {"type": "bool", "default": ignore_reverse_charge,
                                      "description": "Ignore reverse charge during Tally import."}}}, 0


def _object(path, option, *, object_pairs_hook=None):
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=object_pairs_hook)
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise ValueError(f"Use a valid JSON object in the {option} file.") from None
    if not isinstance(payload, dict):
        raise ValueError(f"Use a JSON object in the {option} file.")
    return payload


def _unique_settings(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate setting {key!r}.")
        result[key] = value
    return result


def _load_settings(path):
    from Application.processing.reco.common.two_way_reco_settings_store import resolve_purchase_reco_overrides
    from Application.processing.reco.purchase_2b.tally_vouchers import DEFAULT_IGNORE_REVERSE_CHARGE

    try:
        overrides = _object(path, "--settings", object_pairs_hook=_unique_settings) if path is not None else {}
    except ValueError as exc:
        raise ValueError(f"Invalid --settings file: {exc}") from exc
    ignore_reverse_charge = overrides.pop("ignore_reverse_charge", DEFAULT_IGNORE_REVERSE_CHARGE)
    if type(ignore_reverse_charge) is not bool:
        raise ValueError("ignore_reverse_charge must be true or false.")
    return resolve_purchase_reco_overrides(overrides), ignore_reverse_charge


def _snapshot_inputs(root, paths, options):
    from Application.processing.source_files.read_files import read_source_bytes

    digest = sha256(json.dumps(options, sort_keys=True).encode())
    copies = []
    resolved = set()
    for index, path in enumerate(paths):
        source = path.resolve(strict=True)
        if source in resolved:
            raise ValueError("Each input file must be supplied only once.")
        resolved.add(source)
        content = read_source_bytes(source, fresh=True)
        target = root / str(index) / path.name
        target.parent.mkdir()
        target.write_bytes(content)
        digest.update(sha256(path.name.encode()).digest())
        digest.update(sha256(content).digest())
        copies.append(target)
    return copies, digest.hexdigest()


def _prepare_request(args, root, paths, periods, mapping, effective, ignore_reverse_charge, answers):
    from Application.business_workflows.purchase_reco_input import build_supplied_purchase_request
    from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_file

    workbook, *returns = paths
    notes = returns.pop(0) if args.tally_creditnotes else None
    if args.tally_cdn_sheet and notes is None:
        raise ValueError("Supply --tally-creditnotes with --tally-cdn-sheet.")
    entries = [inspect_gstr2b_json_file(path) for path in returns]
    details = {}
    request, warnings = build_supplied_purchase_request(
        root, workbook, returns, periods, effective, ignore_reverse_charge,
        notes=notes, sheet_name=args.sheet, header_row=args.header_row,
        data_start_row=args.first_data_row, mapping=mapping, return_entries=entries,
        b2b_sheet=args.tally_b2b_sheet, cdn_sheet=args.tally_cdn_sheet, input_details=details,
        allow_minimal=answers.get("purchase_mapping") == {"action": "use_available_columns"},
        cdn_header_row=args.tally_cdn_header_row,
        cdn_mapping=_object(args.tally_cdn_mapping, "--tally-cdn-mapping") if args.tally_cdn_mapping else None,
    )
    if args.tally_b2b_sheet and "tally" not in details:
        raise ValueError("Use --tally-b2b-sheet with an original Tally Voucher Register.")
    return request, warnings, entries, details


def _read_answers(path, identity):
    if path is None:
        return {}
    supplied = _object(path, "--answers")
    if supplied.get("input_fingerprint") != identity or not isinstance(supplied.get("answers"), dict):
        raise ValueError("Review answers are out of date or malformed. Run again without --answers to review the current input.")
    return supplied["answers"]


def _review(args, review, identity, warnings, answers, confirmed, input_questions):
    from Application.business_workflows.processing_review_workflow import (
        apply_purchase_answers, purchase_question_page, purchase_question_rows, purchase_questions,
    )

    published = purchase_questions(review, files_only=True)
    if "purchase_mapping" in confirmed and "minimal_matching" in published:
        answers.setdefault("minimal_matching", {"action": "apply", "values": {"minimal_matching_enabled": True}})
    answer_errors = {}
    state, pending = apply_purchase_answers(review, answers, answer_errors=answer_errors)
    rejected = {phase: answers[phase] for phase in answer_errors if phase in answers}
    answers = {phase: answer for phase, answer in answers.items() if phase not in answer_errors}
    target, separator, group_ref = (args.review_question or "").partition("/")
    if target and target not in published and target not in input_questions:
        raise ValueError("Choose a question ID from the current review.")
    group_id = None
    if separator:
        if target != "grouping" or not group_ref.isdecimal():
            raise ValueError("Use grouping/FIRST_ROW_ID from the current grouping question.")
        group_id = int(group_ref)
        if not any(row.get("first_row_id") == group_id for row in purchase_question_rows(review, target)):
            raise ValueError("Choose a group first row ID from the current review.")
    if pending and not answer_errors and not args.json and sys.stdin.isatty():
        for phase in list(pending):
            if target and phase != target:
                continue
            item = published[phase]
            print(item["question"], file=sys.stderr)
            for index, choice in enumerate(item["choices"], start=1):
                print(f"{index}. {choice}", file=sys.stderr)
            rows, _ = purchase_question_page(review, phase, args.review_page, group_id=group_id)
            if rows:
                print(json.dumps(rows[:5], default=str, ensure_ascii=True), file=sys.stderr)
            print("Enter a number, or press Enter to stop and save answers separately.", file=sys.stderr)
            entered = input().strip()
            if not entered:
                break
            if not entered.isdecimal() or not 1 <= int(entered) <= len(item["choices"]):
                raise ValueError("Choose a listed number.")
            action = item["choices"][int(entered) - 1]
            answer = {"action": action}
            if action == "apply":
                print(json.dumps(item["answer_options"]), file=sys.stderr)
                print("Enter a JSON object containing your selected values.", file=sys.stderr)
                answer["values"] = json.loads(input())
            answers[phase] = answer
            state, pending = apply_purchase_answers(review, answers, answer_errors=answer_errors)
            if answer_errors:
                answers.pop(phase)
                break
    if not pending and not answer_errors and not input_questions:
        return state, None, answers
    for phase in pending:
        pending[phase] = published[phase]
        if target and phase != target:
            continue
        rows, more = purchase_question_page(review, phase, args.review_page, group_id=group_id)
        if rows or pending[phase].get("count"):
            pending[phase].update(rows=rows, more_rows=more)
    return state, {
        "status": "review_required", "questions": {**input_questions, **pending}, "page": args.review_page, "warnings": warnings,
        **({"answer_errors": answer_errors, "rejected_answers": rejected} if answer_errors else {}),
        "answer_template": {"input_fingerprint": identity, "answers": {**confirmed, **answers}},
        "next_step": ('Save the answer template as JSON, add each choice under answers by question ID as '
                      '{"action": CHOICE, "values": {FIELD: VALUE}} (see answer_examples), and rerun with --answers.'),
    }, answers


def _input_questions(request, details, answers):
    confirmed = {}
    questions = {}
    mapping_answer = answers.pop("purchase_mapping", None)
    company_answer = answers.pop("company_identity", None)
    if request is None and "tally_mapping" in details:
        questions["tally_mapping"] = {
            "question": "Map the Tally Voucher Register columns that were not recognised.", "choices": ["set_columns"],
            "registers": details["tally_mapping"], "instruction": _TALLY_MAPPING_STEP,
        }
    elif request is None:
        inspection = details["inspection"]
        choices = ["set_columns"]
        if inspection["import_mode"] == "minimal" and not inspection["requires_mapping_review"]:
            choices.append("use_available_columns")
        questions["purchase_mapping"] = {
            "question": "Review the purchase register worksheet, header and columns.", "choices": choices,
            "instruction": "Use --mapping, --sheet, --header-row or --first-data-row to correct the selection. "
                           "If offered, use_available_columns approves minimal matching with the existing tolerances.",
            **({"answer_examples": {"use_available_columns": {"action": "use_available_columns"}}}
               if "use_available_columns" in choices else {}),
        }
    elif mapping_answer == {"action": "use_available_columns"} and details.get("inspection", {}).get("import_mode") == "minimal":
        confirmed["purchase_mapping"] = mapping_answer
    elif mapping_answer is not None:
        raise ValueError("The mapping answer does not match the current register review.")
    if not details["company_verified"]:
        if company_answer == {"action": "confirm"}:
            confirmed["company_identity"] = company_answer
        else:
            questions["company_identity"] = {
                "question": "Confirm that the purchase register and the GSTR-2B files belong to the same business.",
                "choices": ["confirm"],
                "answer_examples": {"confirm": {"action": "confirm"}},
            }
    return questions, confirmed


def _register_selection(details):
    if "inspection" in details:
        return {key: details["inspection"][key] for key in ("sheet_name", "header_row", "data_start_row", "column_mapping", "import_mode")}
    return details.get("tally", {})


def _run(args):
    from Application.processing.core import StatusEnum
    from Application.processing.reco.purchase_2b.purchase_input import load_supplied_purchase_inputs
    from Application.processing.reco.purchase_2b.register_mapping import validate_purchase_header_row
    from Application.processing.reco.purchase_2b.service import prepare_purchase_vs_2b_service, run_purchase_vs_2b_service
    from Application.processing.source_files.xlsx_workbook import WorkbookValidationError, validate_export_workbook

    periods = list(dict.fromkeys(args.period))
    if any(not re.fullmatch(r"(0[1-9]|1[0-2])[0-9]{4}", period) for period in periods):
        raise ValueError("Use MMYYYY for every --period.")
    if args.review_page < 1:
        raise ValueError("Use a positive --review-page.")
    validate_purchase_header_row(args.header_row)
    destination = args.out.absolute() if args.out and not args.prepare_only else None
    if not args.prepare_only:
        if destination is None or destination.suffix.lower() != ".xlsx" or not destination.parent.is_dir():
            raise ValueError("Choose an .xlsx output in an existing directory with --out.")
        if os.path.lexists(destination):
            raise ValueError("The output file already exists. Choose another path.")
    # TODO: Revisit saving and reusing column mappings per client.
    mapping = _object(args.mapping, "--mapping") if args.mapping else None
    effective, ignore_reverse_charge = _load_settings(args.settings)
    reported_settings = {**effective, "ignore_reverse_charge": ignore_reverse_charge}
    paths = [args.workbook, *([args.tally_creditnotes] if args.tally_creditnotes else []), *args.two_b]
    options = [periods, args.sheet, args.header_row, args.first_data_row, mapping, bool(args.tally_creditnotes), reported_settings]
    if args.tally_b2b_sheet or args.tally_cdn_sheet:
        options.append({"tally_b2b_sheet": args.tally_b2b_sheet, "tally_cdn_sheet": args.tally_cdn_sheet})
    if args.tally_cdn_header_row is not None or args.tally_cdn_mapping:
        options.append({"tally_cdn_header_row": args.tally_cdn_header_row,
                        "tally_cdn_mapping": _object(args.tally_cdn_mapping, "--tally-cdn-mapping") if args.tally_cdn_mapping else None})
    progress = None if args.quiet else lambda message: print(message, file=sys.stderr, flush=True)
    with ExitStack() as output_cleanup:
        with TemporaryDirectory(prefix="fulminate-reco-input-") as input_dir:
            root = Path(input_dir)
            snapshots, identity = _snapshot_inputs(root, paths, options)
            answers = _read_answers(args.answers, identity)
            request, warnings, entries, input_details = _prepare_request(
                args, root, snapshots, periods, mapping, effective, ignore_reverse_charge, answers,
            )
            questions, confirmed = _input_questions(request, input_details, answers)
            selection = _register_selection(input_details)
            if request is None:
                return {"status": "review_required", "questions": questions, "warnings": warnings,
                        "effective_settings": reported_settings, "periods": periods, "register": selection,
                        **({"inspection": input_details["inspection"]} if "purchase_mapping" in questions else {}),
                        "answer_template": {"input_fingerprint": identity, "answers": confirmed},
                        "next_step": (_TALLY_MAPPING_STEP if "tally_mapping" in questions else
                                      "Correct the mapping with the listed flags or save your confirmed answers and rerun with --answers.")}, 3
            prepared_inputs = load_supplied_purchase_inputs(request, entries)
            prepared = prepare_purchase_vs_2b_service(request, supplied_only=True, prepared_inputs=prepared_inputs,
                                                       progress_callback=progress)
            review = prepared.data.review_state
            missing = (review.get("missing_period_plan") or {}).get("periods", [])
            if missing and set(periods) <= set(missing):
                raise ValueError("No selected periods have a complete GSTR-2B return. Supply at least one complete return.")
            state, outstanding, answers = _review(args, review, identity, warnings, answers, confirmed, questions)
            prepared_summary = {"periods": periods, "missing_periods": missing, "register": selection,
                                "effective_settings": reported_settings,
                                "summary": {**prepared.data.summary, "requires_input": int(outstanding is not None)}}
            if outstanding:
                outstanding.update(prepared_summary)
                return outstanding, 3
            if missing:
                warnings.append("Partial reconciliation. Missing GSTR-2B periods: " + ", ".join(missing) + ".")
            if args.prepare_only:
                return {"status": "completed", "prepared": True, **prepared_summary, "warnings": warnings,
                        "answer_template": {"input_fingerprint": identity, "answers": {**confirmed, **answers}}}, 0
            output_dir = output_cleanup.enter_context(TemporaryDirectory(
                prefix=".fulminate-reco-", dir=destination.parent, ignore_cleanup_errors=True,
            ))
            staged = Path(output_dir) / destination.name
            result = run_purchase_vs_2b_service(
                request.model_copy(update={"review_state": state}), supplied_only=True, prepared_inputs=prepared_inputs,
                include_audit=args.json, include_detail_rows=False, destination=staged, progress_callback=progress,
            )
            if result.status != StatusEnum.SUCCESS or not staged.is_file():
                raise WorkbookValidationError("Reconciliation did not produce a completed workbook.")
            expected = {"Summary", "full_reco", "2b_conso", "books"}
            if effective["partywise_reco_mode"] != "do_not_create":
                expected.add("Partywise")
            if effective["unmatched_sheets_mode"] in {"separate", "both"}:
                expected.update(("In books, not in 2B", "In 2B, not in books"))
            if effective["unmatched_sheets_mode"] in {"combined", "both"}:
                expected.add("unmatched")
            if effective["purchase_reco_preserve_original_books_import"]:
                expected.add("books_raw")
            if missing:
                expected.add("Coverage")
            validate_export_workbook(staged, expected_sheets=expected)
            warnings.extend(result.data.details.get("warnings", []))
            payload = {
                "status": "completed", "output": str(destination), "output_validated": True, "warnings": warnings,
                "periods": periods, "missing_periods": missing, "summary": result.data.summary,
                "effective_settings": reported_settings,
            }
            if args.json:
                details = result.data.details
                payload["audit"] = {**details["audit"], "input_fingerprint": identity}
                payload["register"] = selection
                payload.update({key: details[key] for key in ("counts_by_status", "counts_by_algo_tier", "counts_by_match_step",
                                "source_description", "supplier_gstin_mapping_application") if key in details})
                _json_result(payload)
        try:
            _publish_workbook(staged, destination)
        except FileExistsError:
            raise ValueError("The output file already exists. Choose another path.") from None
        return payload, 0


def _json_result(payload):
    try:
        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"), default=str, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Reconciliation returned an invalid JSON result.") from exc


def _run_with_input_errors(args):
    from loguru import logger
    from Application.processing.algo.v2.progress import RecoMemorySafetyError
    from Application.processing.source_files.file_access import SourceFileInUseError
    from Application.processing.source_files.xlsx_workbook import WorkbookValidationError

    logger.disable("Application")
    try:
        if args.reco_operation == "inspect":
            return _inspect(args)
        if args.reco_operation == "settings":
            return _settings()
        return _run(args)
    except (RecoMemorySafetyError, MemoryError) as exc:
        payload = {"status": "error", "code": "MEMORY_SAFETY_STOP",
                   "message": str(exc) or "Reconciliation stopped because there was insufficient memory."}
        if reason := getattr(exc, "reason", None):
            payload["reason"] = reason
        return payload, 1
    except SourceFileInUseError as exc:
        return {"status": "error", "code": "IO_ERROR", "message": str(exc)}, 1
    except WorkbookValidationError as exc:
        return {"status": "error", "code": "EXPORT_ERROR", "message": str(exc)}, 1
    except ValueError as exc:
        details = getattr(exc, "details", None)
        return {"status": "error", "code": "INPUT_ERROR", "message": str(exc)[:500],
                **({"details": details} if details else {})}, 1
    except OSError:
        return {
            "status": "error", "code": "IO_ERROR",
            "message": "Could not read a source file or save the output. Check paths and file access.",
        }, 1
    finally:
        logger.enable("Application")


def execute(args):
    rendered = None
    try:
        with ExitStack() as context:
            if args.json:
                quiet_stdout = context.enter_context(open(os.devnull, "w"))
                context.enter_context(redirect_stdout(quiet_stdout))
            payload, code = _run_with_input_errors(args)
            if args.json or code == 3:
                rendered = _json_result(payload)
    except KeyboardInterrupt:
        payload, code = {"status": "error", "code": "CANCELLED", "message": "Reconciliation cancelled."}, 130
    except Exception as exc:
        origin = exc.__traceback__
        while origin is not None and origin.tb_next is not None:
            origin = origin.tb_next
        location = f" at {origin.tb_frame.f_code.co_name}:{origin.tb_lineno}" if origin is not None else ""
        with suppress(OSError, ValueError):
            print(f"Purchase Reco internal error ({type(exc).__name__}){location}.", file=sys.stderr)
        payload, code = {"status": "error", "code": "INTERNAL_ERROR",
                         "message": "Reconciliation stopped because of an unexpected error."}, 1
    if args.json or code == 3 or (code == 0 and "output" not in payload):
        print(rendered if rendered is not None else _json_result(payload))
    else:
        for warning in payload.get("warnings", ()):
            print(warning, file=sys.stderr)
        print(payload.get("message") or payload["output"], file=sys.stderr if code else sys.stdout)
    return code
