"""Client-bound inputs and producer for the annual working paper."""
import asyncio
import tempfile
from pathlib import Path

from Application.business_workflows.private_destinations import checked_destination
from Application.path_layout import others_dir
from Application.sidecar.preparation_files import identity
from Application.sidecar.preparation_jobs import check_stop, prompt
from Application.sidecar.preparation_catalog import ANNUAL_RECO_KEY
from Application.sidecar.upload_limits import GSTR9_PDF_BYTES as MAX_PDF_BYTES

WORKINGS_KEY = "workings:gstr9"
PDF_KEYS = {"summary_pdf": "system_computed", "draft_pdf": "draft"}


def validate_pdf(path: Path, kind: str, gstin: str) -> None:
    from Application.processing.exporters.returns.gstr9_working_paper import parse_document
    if path.stat().st_size > MAX_PDF_BYTES or path.stat().st_size == 0:
        raise ValueError("PDF is empty or exceeds 25 MB.")
    document = parse_document(path, PDF_KEYS[kind], "2025-26")
    if document["metadata"].get("gstin") != gstin:
        raise ValueError("PDF does not match the selected client.")


def find_pdfs(job: dict) -> dict[str, Path]:
    roots = [others_dir(job["root"], job["gstin_folder"]), job["client_root"] / "2025-26" / "GSTR9"]
    candidates = []
    for root in roots:
        root = checked_destination(job["client_root"], root)
        if root.is_dir():
            candidates.extend(p for p in root.glob("*.pdf") if p.is_file())
    dated = []
    for path in candidates:
        try:
            path = checked_destination(job["client_root"], path)
            dated.append((path.stat().st_mtime_ns, path))
        except (ValueError, OSError):
            continue
    candidates = [path for _, path in sorted(dated, key=lambda item: item[0], reverse=True)]
    found = {}
    for path in candidates:
        for key in PDF_KEYS.keys() - found.keys():
            try:
                validate_pdf(path, key, job["client"].gstin)
            except Exception:
                continue
            found[key] = path
    return found


async def prepare(job: dict) -> None:
    if WORKINGS_KEY not in job["rows"]:
        return
    job["gstr9_skip_missing"] = bool(job.get("available_files_only") or job.get("skip_portal_downloads"))
    if job["gstr9_skip_missing"]:
        return
    while True:
        found = await asyncio.to_thread(find_pdfs, job)
        check_stop(job)
        missing = [key for key in PDF_KEYS if key not in found]
        if not missing:
            return
        action = await prompt(job, {"kind": "gstr9_missing", "missing_pdfs": missing,
                                    "available_actions": ["check_pdfs", "download_all", "proceed"],
                                    "message": "Choose the missing PDFs, download them, or continue without the working paper."})
        if action == "check_pdfs":
            continue
        job["gstr9_skip_missing"] = action == "proceed"
        return


async def produce(job: dict, key: str) -> None:
    from Application.processing.exporters.returns.gstr9_working_paper import generate_working_paper, publish_named_working_paper
    from Application.processing.parsers.gstr9_pdf import GSTR9ParseError
    found = await asyncio.to_thread(find_pdfs, job)
    row = job["rows"][key]
    for name in PDF_KEYS:
        selected = job["rows"].get("portal:" + name, {})
        sources = selected.get("sources", [])
        if selected.get("status") == "ready" and sources:
            path, expected = sources[0]
            if identity(path) != expected:
                raise ValueError("A source PDF changed; retry the package.")
            found[name] = path
    if len(found) != 2:
        row.update(status="blocked", message="Both GSTR-9 PDFs are required. Import or download them and retry.")
        return
    sources = [(found[name], identity(found[name])) for name in PDF_KEYS]
    output = checked_destination(job["folder"], job["folder"] / "Workings" / "GSTR-9 & 9C Workings - 2025-26.xlsx")
    from Application.sidecar import preparation_gstr9_8a as table8a
    if ANNUAL_RECO_KEY in job["rows"]:
        from Application.sidecar.preparation_annual_reco import table8a_candidates
        chosen = await table8a_candidates(job)
    else:
        chosen = await table8a.choose(job, prompt)
    check_stop(job)
    listing_note = job.pop("gstr9_8a_note", "")
    output.parent.mkdir(parents=True, exist_ok=True)
    note, eight_a_sources = "", []
    # Staged beside the output so publishing is a same-volume rename; removed with everything in it.
    with tempfile.TemporaryDirectory(prefix=".gstr9-", dir=output.parent) as staging:
        staged = Path(staging) / "paper.xlsx"
        try:
            result = await asyncio.to_thread(generate_working_paper, "2025-26", staged, found["summary_pdf"], found["draft_pdf"], expected_gstin=job["client"].gstin)
        except (ValueError, GSTR9ParseError):
            row.update(status="failed", message="The PDFs are incompatible or could not be read. Check both PDFs and retry.")
            return
        if chosen:
            try:
                outcome, eight_a_sources = await asyncio.to_thread(table8a.add, staged, found["draft_pdf"], job["client"].gstin, job, chosen, Path(staging))
                note = table8a.OUTCOME_NOTES[outcome.status]
                row["issues"] = row.get("issues") or outcome.status != "match"
            except table8a.Table8ANotUsed as exc:
                note = str(exc)
                row["issues"] = True
        check_stop(job)
        if any(identity(path) != expected for path, expected in [*sources, *eight_a_sources]):
            raise ValueError("A source file changed during generation.")
        name = result.get("validation", {}).get("suggested_filename") or output.name
        replacement = None
        if ANNUAL_RECO_KEY in job["rows"]:
            from Application.sidecar.preparation_jobs import verify_binding
            from Application.sidecar.preparation_files import retire_annual_reco
            await verify_binding(job)
            check_stop(job)
            if row.get("files") and row.get("collected"):
                existing = row["files"][0]
                replacement = checked_destination(job["folder"], job["folder"] / existing)
                if replacement.exists() and identity(replacement) != row["collected"][existing]:
                    raise ValueError("The existing working paper changed. Start a new package.")
            if row.get("table8a_sources", []) != eight_a_sources:
                await asyncio.to_thread(retire_annual_reco, job)
        if replacement is not None:
            output = staged.replace(replacement)
        else:
            output = await asyncio.to_thread(publish_named_working_paper, staged, checked_destination(job["folder"], output.with_name(name)))
    row.update(status="ready", message="Working paper generated.", files=[str(output.relative_to(job["folder"]))])
    row["collected"] = {str(output.relative_to(job["folder"])): identity(output)}
    row["input_sources"] = [*sources, *eight_a_sources]
    row["table8a_sources"] = eight_a_sources
    for text in (listing_note, note):
        if text:
            row["notes"].append(text)
    if result["source_warning_count"]:
        row["issues"] = True
        row["notes"].append(f"{result['source_warning_count']} source arithmetic warnings; review the workbook.")
