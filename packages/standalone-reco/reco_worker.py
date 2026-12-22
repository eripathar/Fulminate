"""Private, one-operation worker for the standalone Tauri window."""

from contextlib import redirect_stdout, suppress
from functools import partial
import json
from pathlib import Path
import re
import sys
from traceback import walk_tb
from uuid import uuid4

from Application.processing.reco.common.review_snapshot import (
    REVIEW_DATABASE_NAME, ReviewSessionExpiredError, ReviewSessionMismatchError, materialize_review_payload,
    read_group_members, read_phase_page, review_request_fingerprint, validate_review_session,
)


REGISTER = {".xlsx", ".xls", ".csv"}
TALLY = {".xlsx", ".xlsm"}
RETURN = {".json"}
PHASES = {"phase": read_phase_page, "members": read_group_members}


def _source(root, key, extensions):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9]+", key):
        raise ValueError("Select a file in this window.")
    directory = root / "sources" / key
    paths = list(directory.iterdir()) if directory.is_dir() else []
    if len(paths) != 1 or not paths[0].is_file() or paths[0].is_symlink() or directory.is_symlink():
        raise ValueError("Select the file again.")
    if paths[0].suffix.lower() not in extensions:
        raise ValueError("Choose a file in the supported format.")
    return paths[0]


def _request(root, data):
    from Application.business_workflows.purchase_reco_input import build_supplied_purchase_request
    from Application.processing.reco.common.two_way_reco_settings_store import resolve_purchase_reco_overrides
    from Application.processing.reco.purchase_2b.tally_vouchers import DEFAULT_IGNORE_REVERSE_CHARGE

    periods = list(dict.fromkeys(data.get("periods") or []))
    if not periods or any(not isinstance(value, str) or not re.fullmatch(r"(0[1-9]|1[0-2])[0-9]{4}", value) for value in periods):
        raise ValueError("Choose a valid reconciliation period.")
    mapping = data.get("mapping") or {}
    tally = data.get("tally") or {}
    returns = [_source(root, key, RETURN) for key in dict.fromkeys(data.get("returns") or [])]
    if not returns:
        raise ValueError("Choose at least one GSTR-2B JSON.")
    effective = resolve_purchase_reco_overrides(data.get("settings") or {})
    ignore_rcm = tally.get("ignore_reverse_charge", DEFAULT_IGNORE_REVERSE_CHARGE)
    if type(ignore_rcm) is not bool:
        raise ValueError("Choose a valid reverse-charge option.")
    purchase = _source(root, data.get("purchase"), TALLY if tally else REGISTER)
    notes = _source(root, tally["notes"], TALLY) if tally.get("notes") else None
    return build_supplied_purchase_request(
        root, purchase, returns, periods, effective, ignore_rcm, notes=notes,
        sheet_name=mapping.get("sheet_name"), header_row=mapping.get("header_row"),
        data_start_row=mapping.get("data_start_row"), mapping=mapping.get("column_mapping"),
        b2b_sheet=tally.get("b2b_sheet"), cdn_sheet=tally.get("cdn_sheet"),
        load_tally_rows=partial(_tally_rows, root),
    )


def _tally_import(root, *, b2b_path, b2b_sheet, cdn_path, cdn_sheet, ignore_reverse_charge, **column_options):
    from Application.processing.reco.purchase_2b.tally_vouchers import load_tally_import

    def source_version(path):
        if path is None:
            return None
        stat = path.stat()
        return [str(path), stat.st_size, stat.st_mtime_ns]

    key = [source_version(b2b_path), b2b_sheet, source_version(cdn_path), cdn_sheet, ignore_reverse_charge]
    if column_options:  # Header rows and mappings for changed Tally reports.
        key.append(json.loads(json.dumps(column_options, sort_keys=True, default=str)))
    cache = root / "tally-import.json"
    if cache.is_file():
        imported = json.loads(cache.read_text(encoding="utf-8"))
        if imported["key"] == key:
            return imported
    rows, _, summary = load_tally_import(
        b2b_path=b2b_path, b2b_sheet=b2b_sheet, cdn_path=cdn_path, cdn_sheet=cdn_sheet,
        ignore_reverse_charge=ignore_reverse_charge, **column_options,
    )
    imported = {"key": key, "rows": rows.to_dict("records"), "summary": summary}
    staged = cache.with_suffix(".pending")
    with staged.open("w", encoding="utf-8") as stream:
        json.dump(imported, stream, default=str)
    staged.replace(cache)
    # Prepare and Run must fingerprint the same values even on the first import.
    del imported, rows
    return json.loads(cache.read_text(encoding="utf-8"))


def _tally_rows(root, **options):
    return _tally_import(root, **options)["rows"]


def _worker_progress(root, message):
    if (root / "worker-stop").exists():
        from asyncio import CancelledError

        raise CancelledError
    target = root / "worker-progress.json"
    staged = target.with_suffix(".pending")
    try:
        staged.write_text(json.dumps(message), encoding="utf-8")
        staged.replace(target)
    except OSError:
        # Progress is best effort. A concurrent Windows reader can hold the previous record open.
        pass


def _prepare(root, request, **callbacks):
    from Application.processing.reco.purchase_2b.service import prepare_purchase_vs_2b_service

    fingerprint = review_request_fingerprint(request)
    prepared = prepare_purchase_vs_2b_service(request, supplied_only=True, **callbacks)
    if fingerprint != review_request_fingerprint(request):
        raise ValueError("The selected files changed. Prepare the review again.")
    state = prepared.data.review_state
    missing = (state.get("missing_period_plan") or {}).get("periods", [])
    if set(request.periods).issubset(missing):
        raise ValueError("Supply at least one complete GSTR-2B return for the selected periods.")
    state["available_actions"] = ["import_folder", "proceed"]
    session_id = uuid4().hex
    requires_input = bool(state["requires_input"])
    ticket = {
        "id": session_id, "requires_input": requires_input, "fingerprint": fingerprint,
        "minimal_matching_required": bool(state.get("minimal_matching_required")),
        "has_missing_periods": bool(missing),
    }
    database = _review_database(root, session_id)
    staged_ticket = root / "review.pending"
    committed = False
    try:
        if requires_input:
            callbacks["progress_callback"]("Saving review")
            holder = {"data": {"review_state": state}}
            materialize_review_payload(holder, database, session_id=session_id, request_fingerprint=fingerprint)
            state = holder["data"]["review_state"]
        else:
            state["review_session_id"] = session_id
        callbacks["progress_callback"]("Review prepared")
        staged_ticket.write_text(json.dumps(ticket), encoding="utf-8")
        staged_ticket.replace(root / "review.json")
        committed = True
    finally:
        # A forced stop may leave a staged snapshot. The next successful prepare or
        # the window's cleanup removes it without invalidating the active review.
        if not committed:
            with suppress(OSError):
                staged_ticket.unlink(missing_ok=True)
            with suppress(OSError):
                database.unlink(missing_ok=True)
    for old_snapshot in root.glob(f"*-{REVIEW_DATABASE_NAME}"):
        if old_snapshot != database:
            with suppress(OSError):
                old_snapshot.unlink()
    return {"requires_input": requires_input, "review": state}


def _review_database(root, session_id):
    return root / f"{session_id}-{REVIEW_DATABASE_NAME}"


def _review_ticket(root, session_id):
    ticket_path = root / "review.json"
    if not ticket_path.is_file():
        raise ValueError("Prepare a reconciliation review first.")
    ticket = json.loads(ticket_path.read_text(encoding="utf-8"))
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", session_id) or ticket["id"] != session_id:
        raise ValueError("This review has expired. Prepare it again.")
    return ticket


def _run(root, request, warnings, review, session_id, **callbacks):
    from Application.processing.core import StatusEnum
    from Application.processing.reco.purchase_2b.purchase_workbook import suggested_purchase_filename
    from Application.processing.reco.purchase_2b.service import run_purchase_vs_2b_service

    ticket = _review_ticket(root, session_id)
    fingerprint = review_request_fingerprint(request)
    if ticket["requires_input"]:
        approved = (review.get("minimal_matching_enabled") is True if ticket["minimal_matching_required"]
                    else review.get("missing_invoice_value_action") in {"keep", "compute"})
        if review.get("review_session_id") != session_id or not approved:
            raise ValueError("Complete the reconciliation review before running.")
        validate_review_session(_review_database(root, session_id), request_fingerprint=fingerprint)
        if ticket["has_missing_periods"] and review.get("allow_missing_periods") is not True:
            raise ValueError("Add the missing GSTR-2B returns or approve partial coverage before running.")
    elif ticket["fingerprint"] != fingerprint:
        raise ValueError("The selected files or settings changed. Prepare reconciliation again.")
    result_file = root / "result.xlsx"
    staged = root / "result.pending.xlsx"
    result_file.unlink(missing_ok=True)
    staged.unlink(missing_ok=True)
    try:
        result = run_purchase_vs_2b_service(
            request.model_copy(update={"review_state": review}), supplied_only=True, destination=staged, **callbacks,
        )
        if result.status != StatusEnum.SUCCESS or not staged.is_file():
            raise ValueError("Complete the reconciliation review before running.")
        staged.replace(result_file)
    finally:
        staged.unlink(missing_ok=True)
    data = result.data
    diagnostics = [*(data.review_state.get("source_diagnostics") or []), *({"message": message} for message in warnings)]
    return {
        "status": result.status.value, "message": result.message, "errors": [], "warnings": warnings,
        "suggestedFilename": suggested_purchase_filename(data.periods),
        "data": {
            "recoKind": data.reco_kind, "sheetNames": data.sheet_names, "periods": data.periods,
            "summary": data.summary, "details": {}, "reviewState": {"source_diagnostics": diagnostics},
        },
    }


def _dispatch(root, data):
    operation = data.get("operation")
    if operation in PHASES:
        session_id = data.get("session_id")
        _review_ticket(root, session_id)
        selection = "phase_id" if operation == "phase" else "member_ref"
        return PHASES[operation](
            _review_database(root, session_id), **{selection: data[selection]},
            scope=data["scope"], start=data["start"], limit=data["limit"],
        )

    from loguru import logger

    logger.disable("Application")
    if operation == "setup":
        from Application.processing.reco.common.two_way_reco_settings_store import get_two_way_reco_setup_payload

        setup = get_two_way_reco_setup_payload({}, "purchase_vs_2b")
        return dict(setup, fy_options=[], default_fy="", period_rows=[])
    if operation == "template":
        from Application.processing.reco.common.register_import import PURCHASE_REGISTER_IMPORT, generate_register_template

        path = root / "template.xlsx"
        path.unlink(missing_ok=True)
        generate_register_template(path, PURCHASE_REGISTER_IMPORT)
        return True
    if operation == "inspect":
        from Application.business_workflows.purchase_reco_input import inspect_register

        return inspect_register(
            _source(root, data.get("source"), REGISTER), sheet_name=data.get("sheet_name"),
            header_row=data.get("header_row"), column_mapping=data.get("column_mapping"),
        )
    if operation == "sheets":
        from Application.processing.reco.purchase_2b.tally_vouchers import get_sheet_names

        return get_sheet_names(_source(root, data.get("source"), TALLY))
    if operation == "tally":
        if type(data.get("ignore_reverse_charge")) is not bool:
            raise ValueError("Choose a valid reverse-charge option.")
        notes = _source(root, data["notes"], TALLY) if data.get("notes") else None
        imported = _tally_import(
            root,
            b2b_path=_source(root, data.get("source"), TALLY), b2b_sheet=data["b2b_sheet"],
            cdn_path=notes, cdn_sheet=data.get("cdn_sheet"), ignore_reverse_charge=data["ignore_reverse_charge"],
        )
        return {"rowCount": len(imported["rows"]), "summary": imported["summary"]}
    if operation in {"prepare", "run"}:
        progress = partial(_worker_progress, root)
        progress("Checking selected files")
        callbacks = {"progress_callback": progress, "stop_callback": (root / "worker-stop").exists}
        request, warnings = _request(root, data)
        if operation == "prepare":
            return _prepare(root, request, **callbacks)
        review = data.get("review") or {}
        return _run(root, request, warnings, review, data.get("session_id") or review.get("review_session_id"), **callbacks)
    raise ValueError("Unknown reconciliation operation.")


def main():
    from Application.mdlog import log_md, log_md_block

    root = Path(sys.argv[1]).resolve(strict=True)
    app_root = Path(sys.argv[2])
    operation = "request"
    cancelled = ()
    memory_errors = ()
    log_path = None
    try:
        with redirect_stdout(sys.stderr):
            data = json.loads(sys.stdin.buffer.read())
            requested = data.get("operation")
            if requested in ("setup", "inspect", "template", "sheets", "tally", "phase", "members", "prepare", "run"):
                operation = requested
            if operation in ("prepare", "run"):
                from asyncio import CancelledError

                cancelled = (CancelledError,)
                log_path = _start_log(app_root)
                log_md("info", f"Standalone Reco | {operation} started")
                from Application.processing.algo.v2.progress import RecoMemorySafetyError

                memory_errors = (RecoMemorySafetyError,)
            value = _dispatch(root, data)
        response = {"value": value}
    except cancelled:
        response = {"error": "Reconciliation stopped."}
    except (ValueError, ReviewSessionExpiredError, ReviewSessionMismatchError) as exc:
        response = {"error": str(exc)}
    except Exception as exc:
        memory_failure = isinstance(exc, memory_errors)
        if memory_failure:
            message = str(exc)
        elif operation in {"inspect", "sheets", "tally"}:
            message = "Could not read the workbook. Check the selected files and try again."
        elif operation == "template":
            message = "Could not create the Purchase Register template."
        elif operation in {"prepare", "run"}:
            message = "Reconciliation could not complete."
        else:
            message = "Could not complete this action."
        try:
            log_path = log_path or _start_log(app_root)
            if log_path is not None:
                # Error messages and frame locals may contain workbook values or paths.
                frames = (
                    f"- {frame.f_globals.get('__name__', '_')}.{frame.f_code.co_name}:{line}"
                    for frame, line in walk_tb(exc.__traceback__)
                )
                log_md_block("error", f"Standalone Reco | {operation} failed ({type(exc).__name__})", "\n".join(frames))
                if memory_failure:
                    log_md("error", message)
                message += " See the Logs folder beside Fulminate.exe."
            else:
                message += " The log could not be saved beside Fulminate.exe."
        except OSError:
            message += " The log could not be saved beside Fulminate.exe."
        response = {"error": message}
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=True, default=str).encode("utf-8"))


def _start_log(app_root):
    from Application.mdlog import init_run_logger_in

    logs_dir = app_root / "Logs"
    try:
        if not logs_dir.is_symlink() and not logs_dir.is_junction():
            return init_run_logger_in(logs_dir)
    except OSError:
        pass
    return None


if __name__ == "__main__":
    main()
