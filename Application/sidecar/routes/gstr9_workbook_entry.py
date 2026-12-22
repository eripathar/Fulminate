"""Local, account-independent workbook creation using explicitly selected PDFs, optional Table 8A parts and GSTR-2B files."""
from __future__ import annotations

import base64
import logging
import os
from pathlib import Path
import tempfile
import threading

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from dataclasses import dataclass
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from Application.sidecar.security import is_full_development_request
from Application.sidecar.upload_limits import GSTR9_2B_FILES, GSTR9_8A_PARTS, GSTR9_PDF_BYTES
from Application.storage_paths import check_no_links, private_directory, saved_root, configuration_error
from Application.sidecar.config import resolve_app_root
from Application.sidecar.gstr9_workbook_8a import (
    EIGHT_A_SUFFIXES, EightAInput, EightASource, Table8AInputError, add_8a, check_8a_paths,
)
from Application.sidecar.gstr9_workbook_2b import (
    TWO_B_SUFFIX, Table2BInputError, TwoBInput, TwoBSource, add_2b, build_reco, check_2b_paths, draft_gstin, paper_identity,
    select_2b, stage_2b,
)

OUTPUT_NAME = "GSTR-9 & 9C Workings - 2025-26.xlsx"
_TRUE = {"true", "1", "yes", "on", "t", "y"}
_busy = threading.Lock()
LOGGER = logging.getLogger(__name__)
SAME_PDF = "Both selections are the same PDF. Choose the system-computed PDF and the draft GSTR-9 PDF."
BAD_DESTINATION = "Choose an Excel workbook (.xlsx) in an existing folder as the destination."
GENERIC_FAILURE = "Check the PDF types, taxpayer, financial year, and destination, then try again."
# Plain-language replacements for expected input problems raised by the working-paper builder.
_INPUT_PROBLEMS = (
    ("The selected PDF has the wrong document type.",
     "Both PDFs are the same type. Choose one system-computed PDF and one draft GSTR-9 PDF."),
    ("The PDF financial year does not match",
     "The selected PDFs are not for FY 2025-26. Download the FY 2025-26 PDFs from the portal."),
    ("PDF gstin mismatch", "The two PDFs belong to different taxpayers. Choose both PDFs for the same GSTIN."),
    ("PDF legal_name mismatch", "The two PDFs show different legal names. Choose both PDFs for the same taxpayer."),
    ("Unsupported PDF", "A selected PDF is not a GSTR-9 return. Choose the PDFs downloaded from the GSTR-9 page."),
)
UNREADABLE_PDF = "A selected PDF could not be read as a GSTR-9 return. Download it again from the portal and retry."


def friendly_failure(exc: Exception) -> str:
    """Map an expected builder error to a plain-language warning; never echo raw details."""
    from Application.processing.parsers.gstr9_pdf import GSTR9ParseError
    message = str(exc)
    for prefix, friendly in _INPUT_PROBLEMS:
        if message.startswith(prefix):
            return friendly
    return UNREADABLE_PDF if isinstance(exc, GSTR9ParseError) else GENERIC_FAILURE


def host_only(request: Request) -> None:
    caller = getattr(request.state, "caller_identity", None)
    if getattr(caller, "caller_type", "") == "remote_browser":
        import hmac
        from Application.sidecar.remote_manifest import REMOTE_PRINCIPAL_HEADER, admitted_remote_route
        values = request.headers.getlist(REMOTE_PRINCIPAL_HEADER)
        expected = str(getattr(request.app.state, "remote_principal_id", ""))
        if (expected and len(values) == 1 and hmac.compare_digest(values[0], expected)
                and admitted_remote_route(request.method, request.url.path)):
            return
        raise HTTPException(403, "Remote operation is not permitted.")
    if (getattr(caller, "caller_type", "") not in {"tauri", "browser_dev"}
            or "ui:ordinary" not in getattr(caller, "scopes", ())
            or is_full_development_request(request)):
        raise HTTPException(403, "Workbook creation is available only on the host PC.")


def no_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/gstr9-workbook", dependencies=[Depends(host_only), Depends(no_cache)])


@dataclass
class Destination:
    output: str
    replace: bool = False


def read_pdf(path: str) -> bytes:
    source = Path(path)
    check_no_links(source)
    if not source.is_absolute() or source.suffix.lower() != ".pdf" or not source.is_file():
        raise ValueError("Select a PDF file.")
    with source.open("rb") as handle:
        data = handle.read(GSTR9_PDF_BYTES + 1)
    return check_pdf(data)


def check_standalone_paths(request: Request, paths: tuple[str, ...]) -> None:
    """Pre-session native I/O cannot read or replace managed client files."""
    if not any(paths):
        return
    app_root = Path(getattr(request.app.state, "account_setup_root", resolve_app_root()))
    configured = saved_root(app_root, reload=True)
    if configuration_error(app_root):
        raise HTTPException(403, "Storage settings need recovery before native file selection is available.")
    roots = [app_root / "Downloads"]
    if configured is not None:
        roots.append(configured)
    active = getattr(getattr(request.app.state, "storage", None), "root", None)
    if active is not None:
        roots.append(Path(active))
    for raw in paths:
        if not raw:
            continue
        candidate = Path(raw)
        check_no_links(candidate)
        candidate = candidate.resolve()
        if (any(candidate.is_relative_to(root.resolve()) for root in roots)
                or any((parent / ".fulminate-storage.json").exists() for parent in candidate.parents)):
            raise HTTPException(403, "Choose files and a save location outside Fulminate-managed storage. Open Fulminate to work with saved client files.")


def check_pdf(data: bytes) -> bytes:
    if len(data) > GSTR9_PDF_BYTES:
        raise HTTPException(413, "Each PDF must be no larger than 25 MB.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Select a PDF file.")
    return data


def generate(system: bytes | None, draft: bytes | None, target: Destination | None = None,
             eight_a: EightAInput | None = None, labels: tuple[str, str] = ("system.pdf", "draft.pdf"),
             two_b: TwoBInput | None = None) -> dict:
    if not _busy.acquire(blocking=False):
        raise HTTPException(409, "A workbook is already being created. Wait and try again.")
    try:
        if system is not None and system == draft:
            raise HTTPException(422, SAME_PDF)
        # No account database, saved client files, or selected workspace is used.
        with tempfile.TemporaryDirectory(prefix="fulminate-gstr9-") as temporary:
            folder = private_directory(Path(temporary))
            system_path = folder / "system.pdf" if system is not None else None
            draft_path = folder / "draft.pdf" if draft is not None else None
            if system_path is not None and draft_path is not None:
                system_path.write_bytes(check_pdf(system))
                draft_path.write_bytes(check_pdf(draft))
            from Application.processing.exporters.returns.gstr9_working_paper import generate_working_paper
            from Application.processing.parsers.gstr9_pdf import GSTR9ParseError
            actual_draft, draft_label = draft_path, labels[1]
            try:
                result = generate_working_paper("2025-26", folder / OUTPUT_NAME, system_path, draft_path)
            except GSTR9ParseError as exc:
                if str(exc) != "The selected PDF has the wrong document type.":
                    raise
                result = generate_working_paper("2025-26", folder / OUTPUT_NAME, draft_path, system_path)
                actual_draft, draft_label = system_path, labels[0]
            response = {"source_warning_count": result["source_warning_count"]}
            selection = None
            if two_b and two_b.sources:
                # After the PDF order is settled, so the draft PDF's GSTIN is the one every 2B file must state.
                selection = select_2b(stage_2b(two_b.sources, folder), draft_gstin(actual_draft))
                if selection.gaps and selection.gaps != two_b.approved_gaps:
                    # Nothing is saved; the user confirms these exact months, or adds the files.
                    return {"missing_2b": {"missing": selection.absent, "incomplete": selection.incomplete}}
            eight_a_rows = reco = None
            if eight_a and eight_a.sources:
                # With 2B as well, the full 8A vs 2B reco is built once here; it falls back to a simple sheet.
                reco_for = (lambda eight_a_workbook: build_reco(eight_a_workbook, selection)) if selection is not None else None
                response["table8a"], eight_a_rows, reco = add_8a(folder / OUTPUT_NAME, actual_draft, draft_label,
                                                                 eight_a.sources, folder, reco_for=reco_for)
            if selection is not None:
                response["table2b"] = add_2b(folder / OUTPUT_NAME, selection, eight_a_rows, reco,
                                             paper_identity(actual_draft) if reco is not None else None)
            workbook = (folder / OUTPUT_NAME).read_bytes()
            if target is None:
                return {
                    **response,
                    "workbook": base64.b64encode(workbook).decode("ascii"),
                    "filename": result.get("validation", {}).get("suggested_filename", OUTPUT_NAME),
                }
            destination = Path(target.output)
            check_no_links(destination)
            if not destination.is_absolute() or destination.suffix.lower() != ".xlsx" or not destination.parent.is_dir():
                raise HTTPException(422, BAD_DESTINATION)
            pending = None
            try:
                with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".xlsx", delete=False) as stream:
                    pending = Path(stream.name)
                    stream.write(workbook)
                if target.replace:
                    os.replace(pending, destination)
                elif os.name == "nt":
                    # Windows rename refuses an existing destination without requiring hard links.
                    os.rename(pending, destination)
                else:
                    os.link(pending, destination)
            except FileExistsError:
                raise
            except OSError:
                raise HTTPException(422, "Cannot save the workbook. Check the destination, available space, and folder permissions; close the workbook in Excel if it is open.") from None
            finally:
                if pending is not None:
                    pending.unlink(missing_ok=True)
            return response
    except FileExistsError:
        raise HTTPException(409, "The workbook already exists. Confirm replacement to continue.") from None
    except PermissionError:
        raise HTTPException(422, "Cannot save the workbook. Close it in Excel and check folder permissions.") from None
    except HTTPException:
        raise
    except (Table8AInputError, Table2BInputError) as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception as exc:
        # Type only: messages can carry source values.
        LOGGER.warning("GSTR-9 workbook creation failed: %s", type(exc).__name__)
        raise HTTPException(422, friendly_failure(exc)) from None
    finally:
        _busy.release()


def _text(form, name: str) -> str:
    value = form.get(name, "")
    if not isinstance(value, str):
        raise HTTPException(422, "Select exactly one source for each PDF.")
    return value


def _file(form, name: str) -> UploadFile | None:
    value = form.get(name)
    if value is not None and not isinstance(value, UploadFile):
        raise HTTPException(422, "Select exactly one source for each PDF.")
    return value


def _label(raw: str) -> str:
    return (Path(str(raw).replace("\\", "/")).name or "Table 8A")[:120]


@router.post("/upload")
async def upload(request: Request):
    form = None
    try:
        try:
            # Starlette refuses an extra file part before spooling it; the byte budget is the middleware's.
            form = await request.form(max_files=2 + GSTR9_8A_PARTS + GSTR9_2B_FILES,
                                      max_fields=9 + GSTR9_8A_PARTS + GSTR9_2B_FILES)
        except StarletteHTTPException:
            raise HTTPException(422, f"Select two PDFs, at most {GSTR9_8A_PARTS} Table 8A files and at most {GSTR9_2B_FILES} GSTR-2B files.") from None
        system, draft = _file(form, "system"), _file(form, "draft")
        system_path, draft_path, output = _text(form, "system_path"), _text(form, "draft_path"), _text(form, "output")
        replace = _text(form, "replace").lower() in _TRUE
        empty = _text(form, "empty").lower() in _TRUE
        eight_a_files = form.getlist("table8a")
        eight_a_paths = form.getlist("table8a_path")
        if not all(isinstance(item, UploadFile) for item in eight_a_files) or not all(isinstance(item, str) and item for item in eight_a_paths):
            raise HTTPException(422, "Select Table 8A Excel (.xlsx) or ZIP files.")
        two_b_files, two_b_paths = form.getlist("table2b"), form.getlist("table2b_path")
        if not all(isinstance(item, UploadFile) for item in two_b_files) or not all(isinstance(item, str) and item for item in two_b_paths):
            raise HTTPException(422, "Select GSTR-2B JSON (.json) files.")
        approved = tuple(sorted(filter(None, _text(form, "allow_missing_2b").split(","))))
        if any(len(period) != 6 or not period.isdigit() for period in approved):
            raise HTTPException(422, "The confirmed GSTR-2B months are not valid. Generate again.")
        caller = getattr(request.state, "caller_identity", None)
        if getattr(caller, "caller_type", "") == "remote_browser" and (system_path or draft_path or output or replace or eight_a_paths or two_b_paths):
            raise HTTPException(403, "Remote workbook creation requires uploaded files.")
        if empty and (system is not None or draft is not None or system_path or draft_path or eight_a_files or eight_a_paths
                      or two_b_files or two_b_paths):
            raise HTTPException(422, "An empty workbook cannot include PDF, Table 8A or GSTR-2B files.")
        if not empty and ((system is None) == (not system_path) or (draft is None) == (not draft_path)):
            raise HTTPException(422, "Select exactly one source for each PDF.")
        if len(eight_a_files) + len(eight_a_paths) > GSTR9_8A_PARTS:
            raise HTTPException(422, f"Select at most {GSTR9_8A_PARTS} Table 8A files.")
        if any(Path(item.filename or "").suffix.lower() not in EIGHT_A_SUFFIXES for item in eight_a_files):
            raise HTTPException(422, "Select Table 8A Excel (.xlsx) or ZIP files.")
        if len(two_b_files) + len(two_b_paths) > GSTR9_2B_FILES:
            raise HTTPException(422, f"Select at most {GSTR9_2B_FILES} GSTR-2B files.")
        if any(Path(item.filename or "").suffix.lower() != TWO_B_SUFFIX for item in two_b_files):
            raise HTTPException(422, "Select GSTR-2B JSON (.json) files.")
        if system_path or draft_path or output or replace or eight_a_paths or two_b_paths:
            from Application.sidecar.client_access import require_native_path
            require_native_path(request)
        await run_in_threadpool(check_standalone_paths, request, (system_path, draft_path, output, *eight_a_paths, *two_b_paths))
        try:
            used = await run_in_threadpool(check_8a_paths, eight_a_paths) if eight_a_paths else 0
            if two_b_paths:
                await run_in_threadpool(check_2b_paths, two_b_paths, used=used)
        except (Table8AInputError, Table2BInputError) as exc:
            raise HTTPException(422, str(exc)) from None
        system_bytes = None if empty else await system.read(GSTR9_PDF_BYTES + 1) if system else await run_in_threadpool(read_pdf, system_path)
        draft_bytes = None if empty else await draft.read(GSTR9_PDF_BYTES + 1) if draft else await run_in_threadpool(read_pdf, draft_path)
        labels = (_label(system.filename if system else system_path), _label(draft.filename if draft else draft_path))
        eight_a = EightAInput([EightASource(_label(item.filename or ""), upload=item) for item in eight_a_files]
                              + [EightASource(_label(path), path=path) for path in eight_a_paths])
        two_b = TwoBInput([TwoBSource(_label(item.filename or ""), upload=item) for item in two_b_files]
                          + [TwoBSource(_label(path), path=path) for path in two_b_paths], approved)
        return await run_in_threadpool(generate, system_bytes, draft_bytes, Destination(output, replace) if output else None,
                                       eight_a, labels, two_b)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Choose two readable PDF files and try again.") from None
    finally:
        if form is not None:
            await form.close()
