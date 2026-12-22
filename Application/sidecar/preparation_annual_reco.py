"""Annual Package adapter for the 8A versus 2B worker."""
import asyncio
import tempfile
from pathlib import Path

from fastapi import HTTPException

from Application.business_rules.period_rules import get_fy_periods
from Application.business_workflows.private_destinations import checked_destination
from Application.modules.registry import has_module
from Application.sidecar import preparation_gstr9_8a as table8a
from Application.sidecar.preparation_catalog import ANNUAL_RECO_KEY, PACKAGE_FY, RAW_TWO_B_KEY, annual_reco_periods
from Application.sidecar.preparation_files import identity, publish_annual_reco
from Application.sidecar.preparation_jobs import check_stop, prompt, verify_binding
from Application.sidecar.temp_cleanup import temp_directory
from Application.storage_paths import private_directory


def _scratch() -> Path:
    return private_directory(temp_directory("reco-imports") / "annual-package")


def _check_table8a(job, chosen):
    from Application.processing.exporters.returns.gstr9_table8a import check_part_coherence
    from Application.processing.reco.annual_8a_2b.adapter import load_8a_parts

    with tempfile.TemporaryDirectory(dir=_scratch()) as directory:
        copies = table8a.snapshot(job, chosen, Path(directory))
        check_part_coherence(load_8a_parts(
            [path for path, _ in copies], expected_gstin=job["client"].gstin, fy=PACKAGE_FY,
        ))


async def _download_table8a(job) -> list[table8a.Candidate]:
    from Application.sidecar.preparation_producers import JOB_OBSERVATION_SECONDS, session
    from Application.sidecar.routes.gstr9 import Gstr9StartRequest, _JOBS, start_gstr9_job

    sid = await session(job, "Table 8A")
    if not sid:
        return []
    await verify_binding(job)
    check_stop(job)
    child = job["children"].setdefault("annual_8a_input", {})
    if not child.get("id"):
        try:
            started = await start_gstr9_job(
                Gstr9StartRequest(session_id=sid, artifacts=["table8a"], client_id=job["client"].client_id),
                user=job["user"], on_started=lambda value: child.update(id=value),
            )
            child["id"] = started["job_id"]
        except Exception:
            if not child.get("id"):
                job["children"].pop("annual_8a_input", None)
                raise
    state = _JOBS[child["id"]]
    while state["status"] == "running":
        job["message"] = state["message"]
        await asyncio.sleep(JOB_OBSERVATION_SECONDS)
    if state.get("task"):
        await asyncio.gather(state["task"], return_exceptions=True)
    job["children"].pop("annual_8a_input", None)
    check_stop(job)
    await verify_binding(job)
    return [
        table8a.Candidate(f"download-{index}", Path(item["path"]), tuple(item["identity"]), Path(item["path"]).name)
        for index, item in enumerate(state["outcomes"])
        if item["key"] == "table8a" and item["status"] == "ready" and item.get("identity")
    ]


def _portal_enabled(job) -> bool:
    return has_module("download-pw") and not (job.get("available_files_only") or job.get("skip_portal_downloads"))


async def table8a_candidates(job) -> list[table8a.Candidate]:
    """Use one accepted set for both the working paper and the package reconciliation."""
    if "package_table8a" in job:
        return job["package_table8a"]
    excluded: set[Path] = set()
    offered_download = True
    while True:
        await verify_binding(job)
        check_stop(job)
        chosen = await table8a.choose(job, prompt, excluded=frozenset(excluded))
        if chosen:
            try:
                await asyncio.to_thread(_check_table8a, job, chosen)
            except (OSError, ValueError):
                excluded.update(item.path for item in chosen)
                job["message"] = "The selected Table 8A could not be verified. Checking other saved files."
                continue
            job["package_table8a"] = chosen
            return chosen
        saved, _ = await asyncio.to_thread(table8a.saved_candidates, job)
        if any(item.path not in excluded for item in saved):
            break  # The user declined the saved candidates.
        actions = ["check_8a", "proceed"]
        if offered_download and _portal_enabled(job):
            actions.insert(0, "download_8a")
        action = await prompt(job, {
            "kind": "reco_missing_8a", "available_actions": actions,
            "message": "8A vs 2B needs a verified Table 8A file for FY 2025-26.",
        })
        if action == "proceed":
            break
        if action == "download_8a":
            offered_download = False
            downloaded = []
            try:
                downloaded = await _download_table8a(job)
                if downloaded:
                    await asyncio.to_thread(_check_table8a, job, downloaded)
                    job["package_table8a"] = downloaded
                    return downloaded
            except (OSError, ValueError):
                excluded.update(item.path for item in downloaded)
            except HTTPException as exc:
                if exc.status_code not in {409, 422}:
                    raise
            job["message"] = "Table 8A download was unavailable. Checking saved files."
        else:
            excluded.clear()
    job["package_table8a"] = []
    return []


def _select_two_b(root: Path, folder: str):
    from Application.processing.ingestion.gstr2b_files import inspect_gstr2b_json_payload
    from Application.processing.reco.purchase_2b.adapter import _is_nil_return
    from Application.processing.source_files.select_files import select_files

    selected = select_files(root, folder, annual_reco_periods(), "GSTR2B", "json")
    candidates = {}
    conflicts = set()
    for entry in selected.validated.values():
        if not entry.payload:
            continue
        info = inspect_gstr2b_json_payload(entry.payload, filename=entry.path.name)
        if info["classification"] == "full":
            try:
                candidates.setdefault(entry.period, set()).add(_is_nil_return(info))
            except ValueError:
                if entry.path in selected.files.get(entry.period, ()):
                    conflicts.add(entry.period)
        elif info["classification"] == "detail" and isinstance(info["data"].get("docdata"), dict) and any(info["data"]["docdata"].values()):
            candidates.setdefault(entry.period, set()).add(False)
    conflicts.update(period for period, forms in candidates.items() if len(forms) > 1)
    return selected, conflicts


async def _two_b_inputs(job, row):
    from Application.sidecar.preparation_producers import _acquire_raw_batch, downloadable_raw_cells

    def missing_cells(_selection, root, folder):
        selected, conflicts = _select_two_b(root, folder)
        return [(period, "GSTR2B_json") for period in annual_reco_periods()
                if period not in selected.files and period not in conflicts]

    can_download = _portal_enabled(job)
    while True:
        await verify_binding(job)
        selected, conflicts = await asyncio.to_thread(_select_two_b, job["root"], job["gstin_folder"])
        check_stop(job)
        missing = [period for period in annual_reco_periods() if period not in selected.files and period not in conflicts]
        if not missing and not conflicts:
            return selected
        payload = {"GSTR2B JSON": [*missing, *sorted(conflicts)]}
        cells = [(period, "GSTR2B_json") for period in missing]
        actions = ["recheck_2b", "proceed"]
        if can_download and downloadable_raw_cells(cells):
            actions.insert(0, "download_2b")
        message = f"8A vs 2B requires complete GSTR 2B JSON for all {len(annual_reco_periods())} months."
        if conflicts:
            message += " Resolve conflicting or inconsistent 2B files for " + ", ".join(sorted(conflicts)) + "."
        action = await prompt(job, {"kind": "reco_missing_2b", "message": message,
                                    "missing_payload": payload, "available_actions": actions})
        if action == "proceed":
            row.update(status="blocked", message=message,
                       notes=["Missing 2B periods: " + ", ".join(missing)] if missing else [])
            return None
        if action == "download_2b":
            can_download = False
            await verify_binding(job)
            try:
                await _acquire_raw_batch(job, "raw", cells, generation="wait", find_missing=missing_cells)
            except HTTPException as exc:
                if exc.status_code not in {409, 422}:
                    raise


def _stage_two_b(job, selected, scratch):
    from Application.sidecar.gstr9_workbook_2b import TwoBSource, stage_2b

    inputs = [(period, checked_destination(job["client_root"], path), selected.validated[path])
              for period in annual_reco_periods() for path in selected.files[period]]
    copies = stage_2b([TwoBSource(path.name, path=str(path)) for _, path, _ in inputs], scratch)
    for (_, _, facts), copy in zip(inputs, copies, strict=True):
        if identity(copy) != (facts.size, facts.sha256):
            raise ValueError("A GSTR 2B file changed while it was being prepared. Retry the package.")
    return inputs, copies


def _request(job, eight_a, two_b):
    from Application.business_records.reco_operation_records import RecoOperationRequest
    from Application.business_workflows.reco_request_workflow import build_reco_request
    from Application.processing.reco.common.two_way_reco_settings import get_two_way_reco_setup_payload

    settings = job["annual_reco_settings"]
    effective = get_two_way_reco_setup_payload(settings, "gstr8a_vs_2b")["effective_settings"]
    intent = RecoOperationRequest(
        reco_kind="gstr8a_vs_2b", base_dir=str(job["root"]), gstin_folder=job["gstin_folder"],
        fy=PACKAGE_FY, periods=annual_reco_periods(), annual_8a_paths=list(map(str, eight_a)),
        gstr2b_paths=list(map(str, two_b)), algo_config=effective,
        match_tolerance=effective["pass1_tax_probable_tol"],
        taxable_tolerance=effective["pass1_taxable_probable_tol"],
        date_tolerance_days=effective["pass1_date_probable_tol_days"],
        fuzzy_threshold=effective["pass1_doc_number_probable_percent"] / 100,
        strip_leading_zeros=effective["cleanup_doc_ignore_leading_zeros"],
    )
    return build_reco_request(intent, download_dir=job["root"], settings=settings, tally_row_count=lambda _: 0)


async def _worker(job, request):
    from Application.sidecar.preparation_producers import JOB_OBSERVATION_SECONDS
    from Application.sidecar.reco_coordination import reco_job_manager
    from Application.sidecar.reco_operations import reconciliation_status, start_reconciliation

    await verify_binding(job)
    check_stop(job)
    state = await start_reconciliation(request, job_mode="annual_package", installed_modules={})
    child = job["children"][ANNUAL_RECO_KEY] = {"id": state.job_id}
    try:
        while state.status in {"running", "stopping"}:
            if job.get("stop_requested"):
                await reconciliation_status(child["id"], stop=True)
            else:
                job["message"] = state.last_message or state.message
            await asyncio.sleep(JOB_OBSERVATION_SECONDS)
            state = await reconciliation_status(child["id"])
        check_stop(job)
        result = (state.data or {}).get("data") or {}
        assets = reco_job_manager.jobs[child["id"]].get("completed_output_identity", {})
        if state.status != "done" or not result.get("output_path") or result["output_path"] not in assets:
            raise ValueError("8A vs 2B did not produce a verified workbook.")
        return Path(result["output_path"]), assets[result["output_path"]]
    finally:
        if state.status in {"running", "stopping"}:
            await reconciliation_status(child["id"], stop=True)
            while (await reconciliation_status(child["id"])).status in {"running", "stopping"}:
                await asyncio.sleep(JOB_OBSERVATION_SECONDS)
        job["children"].pop(ANNUAL_RECO_KEY, None)


async def produce(job):
    row = job["rows"][ANNUAL_RECO_KEY]
    chosen = await table8a_candidates(job)
    if not chosen:
        row.update(status="blocked", message="Verified Table 8A is missing. Import it and retry.")
        return
    selected = await _two_b_inputs(job, row)
    if selected is None:
        return
    await verify_binding(job)
    check_stop(job)
    sources = [(item.path, item.identity) for item in chosen]
    workings = job["rows"].get("workings:gstr9", {})
    if workings.get("status") == "ready" and workings.get("table8a_sources") != sources:
        from Application.sidecar.preparation_gstr9_workings import produce as produce_workings
        await produce_workings(job, "workings:gstr9")
        if workings.get("status") != "ready" or workings.get("table8a_sources") != sources:
            row.update(status="blocked", message="Refresh the working paper with the selected Table 8A before retrying.")
            return
    with tempfile.TemporaryDirectory(dir=_scratch()) as directory:
        scratch = Path(directory)
        # The accepted parts were already validated. Snapshot checks the same hashes before the worker reads them.
        eight_a = [path for path, _ in await asyncio.to_thread(table8a.snapshot, job, chosen, scratch)]
        inputs, copies = await asyncio.to_thread(_stage_two_b, job, selected, scratch)
        output, expected = await _worker(job, _request(job, eight_a, copies))
        await verify_binding(job)
        check_stop(job)
        next_fy = set(annual_reco_periods()) - set(get_fy_periods(PACKAGE_FY))
        raw = [(path, copy, (facts.size, facts.sha256))
               for (period, path, facts), copy in zip(inputs, copies, strict=True) if period in next_fy]
        await publish_annual_reco(job, output, expected, raw if RAW_TWO_B_KEY in job["rows"] else [])
    row["input_sources"] = sources + [(path, (facts.size, facts.sha256)) for _, path, facts in inputs]
    months = len(annual_reco_periods())
    row["notes"] = [f"GSTR 2B coverage: {months} of {months} months."] + (
        ["Raw GSTR 2B JSON included for April through October 2026."] if RAW_TWO_B_KEY in job["rows"] else []
    )
