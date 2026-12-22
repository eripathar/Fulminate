"""Attach local files to the current register question of an MCP Purchase Reco."""
import asyncio
from collections import defaultdict
from pathlib import Path
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.datastructures import UploadFile

from Application.processing.source_files.read_files import MAX_SOURCE_BYTES, validated_source_bytes
from Application.sidecar.security import CallerIdentity, require_scope
from Application.sidecar.temp_cleanup import temp_directory
from Application.sidecar.upload_limits import GSTR9_8A_PARTS, save_purchase_upload
from Application.storage_cleanup import remove_tree
from Application.storage_paths import private_directory

router = APIRouter(prefix="/api/mcp", tags=["mcp"], dependencies=[Depends(require_scope("tools:safe"))])
MAX_TWO_B_FILES = 32


async def _current_job(runtime, caller, task_id, question_id):
    record = await runtime.store.get_task(task_id)
    if (not record or record.source != "mcp" or record.principal_id != caller.principal_id
            or record.tool_ref != "reconciliation@1"):
        raise HTTPException(404, "Reconciliation request not found.")
    if record.approval_status not in {"approved", "not_required"} or record.status != "input_required":
        raise HTTPException(409, "The request must be approved and waiting for its input files.")
    try:
        job = await runtime.handlers.processing_job_for_task(record)
    except (LookupError, ValueError, AttributeError):
        raise HTTPException(404, "Reconciliation request not found.") from None
    if (job.status != "input_required" or job.question_id != question_id
            or not {"purchase_register", "annual_8a_files"} & job.questions.keys() or job.command is not None):
        raise HTTPException(409, "The register question changed. Check the current task status.")
    return job


def _validate_inputs(job, workbook, two_b, creditnotes):
    from Application.business_workflows.purchase_reco_input import TallyRegisterError, prepare_tally_register
    from Application.processing.source_files.file_access import SourceFileInUseError
    from Application.processing.source_files.xlsx_workbook import InvalidXlsxError
    from Application.sidecar.tally_import_store import TallyImportStore

    try:
        if workbook.suffix in {".xlsx", ".xls"}:
            validated_source_bytes(workbook)
        if creditnotes is not None:
            validated_source_bytes(creditnotes)
        request, tally_summary = prepare_tally_register(
            job.root, job.folder, job.call.targets[0].identifier_value, job.call.periods,
            workbook, creditnotes, job.settings,
            store=TallyImportStore(workbook.parent / "tally"), gstr2b_paths=two_b,
        )
        if request is None:
            from Application.processing.reco.purchase_2b.register_mapping import inspect_purchase_source

            inspect_purchase_source(workbook)
    except (InvalidXlsxError, SourceFileInUseError, TallyRegisterError):
        raise
    except Exception:
        raise ValueError("The purchase register could not be read. Check the Excel or CSV file.") from None
    _validate_two_b(job, two_b, job.call.periods)
    return request, tally_summary


def _validate_annual_8a(job, parts, labels, two_b):
    from Application.sidecar.processing_tool_8a import build_request, two_b_periods

    for path in parts:
        validated_source_bytes(path)
    _validate_two_b(job, two_b, two_b_periods(job))
    return build_request(job, parts, labels, two_b), ""


def _validate_two_b(job, two_b, periods):
    from Application.processing.ingestion.gstr2b_files import describe_gstr2b_json_set, inspect_gstr2b_json_file
    from Application.processing.ingestion.periods import extract_period_from_name
    from Application.processing.parsers.gstr2bjson import prepare_gstr2b_payload

    grouped = defaultdict(list)
    for path in two_b:
        try:
            info = inspect_gstr2b_json_file(path)
        except (ValueError, TypeError, OSError):
            raise ValueError("A selected GSTR-2B file is not valid JSON return data.") from None
        if info["classification"] == "invalid":
            raise ValueError("A selected GSTR-2B file contains no recognized return data.")
        docdata = info["data"].get("docdata", {})
        if (not isinstance(docdata, dict) or any(not isinstance(entries, list) for entries in docdata.values())
                or any(item.severity == "error"
                       for item in prepare_gstr2b_payload({"data": info["data"]}).diagnostics)):
            raise ValueError("A selected GSTR-2B file contains malformed return records.")
        if info["gstin"] != job.call.targets[0].identifier_value:
            raise ValueError("Each GSTR-2B file must match the saved client's GSTIN.")
        if not (info["data"].get("rtnprd") or info["data"].get("fp")) or info["period"] not in periods:
            raise ValueError("Each GSTR-2B file must match a selected task period.")
        filename_period = extract_period_from_name(path.name)
        if filename_period and filename_period != info["period"]:
            raise ValueError("A GSTR-2B filename and its return period disagree.")
        if "totfiles" in info["data"]:
            declared = info["data"]["totfiles"]
            if (type(declared) not in {int, str} or not re.fullmatch(r"[0-9]{1,2}", str(declared))
                    or not 1 <= int(declared) <= MAX_TWO_B_FILES):
                raise ValueError("The GSTR-2B multipart file count is invalid.")
        grouped[info["period"]].append(info)
    for period, entries in grouped.items():
        try:
            result = describe_gstr2b_json_set(entries, expected_period=period)
        except (ValueError, TypeError, OverflowError):
            raise ValueError("The GSTR-2B multipart metadata is invalid.") from None
        full = result["reason"] == "full_single_file"
        if (not result["complete"]
                or full and (len(entries) != 1 or entries[0]["declared_totfiles"] != 1)
                or not full and not any("totfiles" in entry["data"] for entry in entries)):
            raise ValueError("Provide one complete GSTR-2B return or one complete, nonconflicting multipart set per period.")


def _two_b_filename(file):
    name = file.filename or ""
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,175}\.json", name, re.IGNORECASE)
            or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", name.split(".", 1)[0].rstrip(), re.IGNORECASE)):
        raise HTTPException(422, "Select GSTR-2B JSON files with ordinary filenames. Keep portal multipart filenames.")
    return name


def _part_label(file, index):
    """A display-only Table 8A part name: no control characters or leading spreadsheet formula marks."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", Path(file.filename or "").name).lstrip("=+-@ \t")[:120]
    return name or f"Table 8A part {index}"


@router.post("/purchase-reco/attachments")
async def attach_purchase_inputs(request: Request, caller: CallerIdentity = Depends(require_scope("tools:safe"))):
    if caller.caller_type != "mcp" or not caller.principal_id:
        raise HTTPException(403, "Use the host MCP connector to attach Purchase Reco inputs.")
    runtime = getattr(request.app.state, "tool_runtime", None)
    if runtime is None:
        raise HTTPException(503, "Tool Runtime is unavailable.")
    task_id, question_id = request.query_params.get("task_id", ""), request.query_params.get("question_id", "")
    if not re.fullmatch(r"task_[0-9a-f]{32}", task_id) or not re.fullmatch(r"[0-9a-f]{32}", question_id):
        raise HTTPException(422, "Use the task ID and its current register question ID.")
    job = await _current_job(runtime, caller, task_id, question_id)
    annual = "annual_8a_files" in job.questions
    async with request.form(max_files=MAX_TWO_B_FILES + (GSTR9_8A_PARTS if annual else 2), max_fields=0) as form:
        registers, two_b = form.getlist("table8a" if annual else "workbook"), form.getlist("two_b")
        notes = [] if annual else form.getlist("tally_creditnotes")
        uploads = [*registers, *notes, *two_b]
        if (set(form) - ({"table8a", "two_b"} if annual else {"workbook", "tally_creditnotes", "two_b"})
                or not 1 <= len(registers) <= (GSTR9_8A_PARTS if annual else 1)
                or len(notes) > 1 or len(two_b) > MAX_TWO_B_FILES
                or any(not isinstance(file, UploadFile) or not file.size for file in uploads)):
            raise HTTPException(422, "Supply one to ten Table 8A parts and up to 32 GSTR-2B JSON files." if annual else
                                "Supply one purchase register, optional Tally credit/debit notes and up to 32 GSTR-2B JSON files.")
        if sum(file.size for file in uploads) > MAX_SOURCE_BYTES:
            raise HTTPException(413, "The combined files exceed the upload limit.")
        suffixes = [Path(file.filename or "").suffix.lower() for file in registers]
        suffix = suffixes[0]
        if annual and set(suffixes) - {".xlsx", ".zip"}:
            raise HTTPException(422, "Select Table 8A parts as .xlsx or ZIP files.")
        if not annual and suffix not in {".xlsx", ".xls", ".csv"}:
            raise HTTPException(422, "Select an Excel or CSV purchase register.")
        if notes and Path(notes[0].filename or "").suffix.lower() not in {".xlsx", ".xls"}:
            raise HTTPException(422, "Select an Excel Tally credit/debit note register.")
        names = [_two_b_filename(file) for file in two_b]
        if len({name.casefold() for name in names}) != len(names):
            raise HTTPException(422, "Supply each GSTR-2B file only once.")

        root = private_directory(temp_directory("reco-imports") / "mcp-processing")
        directory = root / uuid4().hex
        directory.mkdir()
        attached = False
        try:
            workbooks = ([directory / f"table8a-{index}{part}" for index, part in enumerate(suffixes, 1)]
                         if annual else [directory / ("purchase-register" + suffix)])
            creditnotes = directory / "tally-creditnotes.xlsx" if notes else None
            paths = [directory / name for name in names]
            targets = [*workbooks, *([creditnotes] if creditnotes else []), *paths]
            for file, path in zip(uploads, targets, strict=True):
                await save_purchase_upload(file, path)
            labels = [_part_label(file, index) for index, file in enumerate(registers, 1)]
            validation = asyncio.create_task(asyncio.to_thread(
                *((_validate_annual_8a, job, workbooks, labels, paths) if annual
                  else (_validate_inputs, job, workbooks[0], paths, creditnotes))))
            try:
                reco_request, tally_summary = await asyncio.shield(validation)
            except asyncio.CancelledError:
                await asyncio.gather(validation, return_exceptions=True)
                raise
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            current = await _current_job(runtime, caller, task_id, question_id)
            if current is not job:
                raise HTTPException(409, "The register question changed. Check the current task status.")
            job.attach_purchase_files(None if annual else workbooks[0], directory, paths,
                                      reco_request=reco_request, tally_summary=tally_summary)
            attached = True
        finally:
            if not attached:
                await asyncio.to_thread(remove_tree, directory, boundary=root)
    return {"accepted": True, "task_id": task_id, **({"tally_summary": tally_summary} if tally_summary else {})}
