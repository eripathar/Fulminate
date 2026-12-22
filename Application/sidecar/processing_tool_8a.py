"""GSTR 8A vs 2B for the reconciliation tool: choose the Table 8A parts, then the shared review loop.

Saved parts follow the Annual Package rule: one saved file is used; several are offered by name and the
reply names the parts of one Table 8A download. With none saved, or register_source=attachment, the task
waits for parts attached through the Fulminate CLI. Only private copies of the chosen files are read.
"""
import asyncio
from uuid import uuid4

from Application.sidecar.processing_tool_job import ProcessingInputError

FILES_QUESTION = "annual_8a_files"
PARTS_QUESTION = "annual_8a_parts"


def financial_year(job) -> str:
    from Application.processing.ingestion.periods import period_to_fy

    return period_to_fy(job.call.periods[0])


def two_b_periods(job) -> list[str]:
    """GSTR-2B months the annual reco reads: the FY plus the following April to October."""
    from Application.processing.reco.annual_8a_2b.adapter import fy_periods_with_8a_window

    return fy_periods_with_8a_window(financial_year(job))


def check_selection(question, selected) -> bool:
    """True for a valid part selection; a ValueError explains an invalid one."""
    from Application.sidecar.preparation_gstr9_8a import PROMPT_KIND, validate_selection

    if not question:
        return False
    validate_selection({"kind": PROMPT_KIND, "files": question["parts"]}, "use_selected", list(selected or []))
    return True


def build_request(job, paths, labels, two_b_paths=()):
    """Check the parts belong together and to this client and FY, then build the shared reco request."""
    from Application.business_records.reco_operation_records import RecoOperationRequest
    from Application.business_workflows.reco_request_workflow import build_reco_request
    from Application.processing.exporters.returns.gstr9_table8a import check_part_coherence
    from Application.processing.reco.annual_8a_2b.adapter import EightAIdentityError, load_8a_parts
    from Application.processing.reco.common.two_way_reco_settings import get_two_way_reco_setup_payload

    fy = financial_year(job)
    try:
        check_part_coherence(load_8a_parts(
            paths, expected_gstin=job.call.targets[0].identifier_value, fy=fy, labels=list(labels),
        ))
    except EightAIdentityError:
        raise ProcessingInputError(f"The Table 8A belongs to another GSTIN or is not for FY {fy}.") from None
    except ValueError as exc:
        raise ProcessingInputError(str(exc)) from None
    except Exception:
        raise ProcessingInputError("The Table 8A files could not be read. Check the Excel or ZIP parts.") from None
    effective = get_two_way_reco_setup_payload(job.settings, "gstr8a_vs_2b")["effective_settings"]
    intent = RecoOperationRequest(
        reco_kind="gstr8a_vs_2b", base_dir=str(job.root), gstin_folder=job.folder, periods=list(job.call.periods),
        fy=fy, annual_8a_paths=[str(path) for path in paths], gstr2b_paths=[str(path) for path in two_b_paths],
        algo_config=effective, match_tolerance=effective["pass1_tax_probable_tol"],
        taxable_tolerance=effective["pass1_taxable_probable_tol"],
        date_tolerance_days=effective["pass1_date_probable_tol_days"],
        fuzzy_threshold=effective["pass1_doc_number_probable_percent"] / 100,
        strip_leading_zeros=effective["cleanup_doc_ignore_leading_zeros"],
    )
    return build_reco_request(intent, download_dir=job.root, settings=job.settings, tally_row_count=lambda _: 0)


def _client(job) -> dict:
    return {"client_root": job.root / job.folder, "root": job.root, "gstin_folder": job.folder}


async def _use_saved_parts(job, candidates, omitted):
    from Application.sidecar.preparation_gstr9_8a import Table8ANotUsed, snapshot
    from Application.sidecar.temp_cleanup import temp_directory
    from Application.storage_paths import private_directory

    chosen = candidates
    if len(candidates) > 1:
        message = "Several saved Table 8A files were found. Choose every part of one Table 8A download."
        if omitted:
            message += f" {omitted} older file(s) are not listed."
        command = await job.wait(message, {PARTS_QUESTION: {
            "question": message, "choices": ["use_selected"],
            # "files" is a redacted runtime key; the offered parts carry only an ID, name and size.
            "parts": [{"id": item.id, "name": item.label, "size": item.identity[0]} for item in candidates],
        }})
        selected = set(command.get("selected_files") or ())
        chosen = [item for item in candidates if item.id in selected]
    root = private_directory(temp_directory("reco-imports") / "mcp-processing")
    job.input_directory = root / uuid4().hex
    job.input_directory.mkdir()
    try:
        copies = await asyncio.to_thread(snapshot, _client(job), chosen, job.input_directory)
    except (Table8ANotUsed, OSError, ValueError):
        raise ProcessingInputError("A saved Table 8A file changed, is too large or could not be read. "
                                   "Start a new request.") from None
    job.reco_request = await asyncio.to_thread(
        build_request, job, [path for path, _ in copies], [item.label for item in chosen],
    )


async def run_annual_8a(job):
    from Application.sidecar.preparation_gstr9_8a import saved_candidates

    fy = financial_year(job)
    picker = job.call.arguments.get("register_source", "picker") == "picker"
    candidates, omitted = (await asyncio.to_thread(saved_candidates, _client(job), fy)) if picker else ([], 0)
    if candidates:
        await _use_saved_parts(job, candidates, omitted)
    else:
        message = ((f"No saved Table 8A was found for FY {fy}. " if picker else "")
                   + "Attach every Table 8A Excel or ZIP part with the Fulminate CLI, "
                     "or save them in Fulminate and start a new request.")
        await job.wait(message, {FILES_QUESTION: {
            "question": message, "source": "attachment", "fy": fy, "two_b_periods": two_b_periods(job),
        }})
        if job.reco_request is None:
            raise ProcessingInputError("No Table 8A files were attached. Start a new request.")
    await job.review_and_run("annual_8a_reco")
