"""In-process package lifecycle; child producers remain authoritative."""
import asyncio
import uuid
from pathlib import Path

from fastapi import HTTPException

from Application.business_workflows.private_destinations import checked_destination
from Application.sidecar.preparation_files import collect, has_package_files, identity, write_summary
from Application.sidecar.preparation_sources import missing_cells, missing_labels
from Application.sidecar.preparation_progress import build_package_progress
from Application.sidecar.preparation_catalog import ANNUAL_RECO_KEY

JOBS: dict[str, dict] = {}
START_LOCK = asyncio.Lock()
ACTIVE = {"running", "awaiting_input", "stopping"}


class StopRequested(Exception):
    pass


def check_stop(job: dict) -> None:
    if job.get("stop_requested"):
        raise StopRequested()


def cancellation_message(job: dict, action: str) -> str:
    if has_package_files(job):
        return f"Package {action}. Completed files have been kept."
    return f"Package {action} before any outputs were saved."


async def stop(job: dict) -> dict:
    async with job["lock"]:
        if job["status"] in ACTIVE:
            job["stop_requested"] = True
            job["status"] = "stopping"
            job["message"] = "Stopping package. Waiting for the current operation to finish safely."
            job["prompt"] = None
            if job.get("event"):
                job["event"].set()
        return response(job)


async def verify_binding(job: dict) -> None:
    from Application.tool_runtime.client_directory import ClientDirectory
    from Application.tool_runtime.principal_access import human_principal, load_principal_access
    # By design (L5): checked before each step with the starter's current account, role and
    # grants (not the identity captured at start), so a disabled account stops at the next step.
    access = await asyncio.to_thread(load_principal_access, human_principal(job.get("owner", "")))
    if access is None or not access.allows((job["client"].client_id,)):
        raise HTTPException(403, "You do not have access to this client.")
    current = await ClientDirectory().by_id(job["client"].client_id)
    if (current.gstin, current.gst_login_id) != (job["client"].gstin, job["client"].gst_login_id):
        raise HTTPException(409, "The saved GST client changed. Start a new package.")


def response(job: dict) -> dict:
    from Application.tool_runtime.redaction import redact_runtime_value
    message = str(redact_runtime_value(str(job.get("message") or "")))
    messages = job.setdefault("messages", [])
    if message and (not messages or messages[-1] != message):
        messages.append(message)
    snapshot = {**job, "rows": {key: dict(row) for key, row in job["rows"].items()}}
    return {"job_id": snapshot["id"], "status": snapshot["status"], "message": message,
            "messages": list(messages[-100:]), "progress": build_package_progress(snapshot),
            "rows": [{k: v for k, v in row.items() if k not in {"sources", "input_sources", "collection_group", "collected", "package_stopped", "table8a_sources"}} for row in snapshot["rows"].values()],
            "prompt": snapshot.get("prompt"), "has_files": has_package_files(snapshot)}


async def prompt(job: dict, payload: dict) -> str:
    async with job["lock"]:
        check_stop(job)
        job["prompt"] = {**payload, "id": uuid.uuid4().hex}
        job["event"] = asyncio.Event()
        job["status"] = "awaiting_input"
    await asyncio.to_thread(write_summary, job)
    await job["event"].wait()
    async with job["lock"]:
        check_stop(job)
        job["status"] = "running"
        job["prompt"] = None
        return job.pop("answer")


async def start(selection, items, user, client, root: Path, folder: str) -> dict:
    async with START_LOCK:
        existing = next((job for job in JOBS.values() if job["owner"] == user.user_id and
                         job["selection"].request_id == selection.request_id), None)
        if existing:
            if existing["selection"] != selection:
                raise HTTPException(409, "This request was already used for a different selection.")
            return response(existing)
        active = next((job for job in JOBS.values() if job["client"].client_id == client.client_id
                       and job["status"] in ACTIVE), None)
        if active and active["owner"] == user.user_id:
            return response(active)
        if active:
            raise HTTPException(409, "A package is already running for this client.")
        job_id = uuid.uuid4().hex
        client_root = checked_destination(root, root / folder)
        destination = checked_destination(root, client_root / "2025-26" / "Annual Package" / job_id)
        job = {"id": job_id, "owner": user.user_id, "user": user, "client": client,
               "selection": selection.model_copy(deep=True), "root": root, "client_root": client_root,
               "gstin_folder": folder, "folder": destination, "status": "running", "message": "Checking sources…", "messages": ["Checking sources…"],
               "lock": asyncio.Lock(), "prompt": None, "children": {}, "session_id": "", "missing": {},
               "rows": {item["key"]: {"key": item["key"], "label": item["family"] + " · " + item["label"],
                                      "status": "waiting", "message": "", "files": [], "notes": []} for item in items}}
        from Application.sidecar.conso_route_support import get_2b_conso_display_settings, get_conso_export_settings, get_gstr1_conso_validation_mode, get_gstr2b_source_mode
        job["conso_settings"] = {"two_b": get_2b_conso_display_settings(), "export": get_conso_export_settings(),
                                 "gstr1_validation_mode": get_gstr1_conso_validation_mode(), "source_mode": get_gstr2b_source_mode()}
        if ANNUAL_RECO_KEY in job["rows"]:
            from Application.business_workflows.books_reco_workflow import load_reco_settings
            from Application.sidecar.config import resolve_app_root
            job["annual_reco_settings"] = load_reco_settings(resolve_app_root())
        JOBS[job_id] = job
        from Application.mdlog import log_md
        log_md("info", f"Annual package started | outputs={len(items)}")
        job["task"] = asyncio.create_task(run(job), name="annual-package")
        return response(job)


async def answer(job: dict, request) -> dict:
    async with job["lock"]:
        from Application.tool_runtime.client_directory import ClientDirectory
        current_client = await ClientDirectory().by_id(job["client"].client_id)
        if (current_client.gstin, current_client.gst_login_id) != (job["client"].gstin, job["client"].gst_login_id):
            raise HTTPException(409, "The saved GST client changed. Start a new package.")
        current = job.get("prompt")
        if job["status"] != "awaiting_input" or not current or current["id"] != request.prompt_id:
            raise HTTPException(409, "This question has already been answered. Refresh the package.")
        if request.action not in current["available_actions"]:
            raise HTTPException(409, "That action is not available.")
        from Application.sidecar.preparation_gstr9_8a import validate_selection
        try:
            selected = validate_selection(current, request.action, list(getattr(request, "selected_parts", None) or []))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        if request.session_id:
            from Application.sidecar.session_store import get_session_target
            target = get_session_target(request.session_id)
            if not target or target[0] != job["client"].client_id or target[1] != job["client"].gst_login_id or target[2] != "GST":
                raise HTTPException(409, "The GST session does not belong to this client.")
            job["session_id"] = request.session_id
        if selected:
            job["gstr9_8a_selected"] = selected
        job["answer"] = request.action
        job["prompt"] = None
        job["status"] = "running"
        job["event"].set()
        return response(job)


async def retry(job: dict) -> dict:
    async with START_LOCK, job["lock"]:
        if job["status"] in ACTIVE:
            return response(job)
        if any(other is not job and other["client"].client_id == job["client"].client_id and other["status"] in ACTIVE for other in JOBS.values()):
            raise HTTPException(409, "Another package is already running for this client.")
        for row in job["rows"].values():
            if row.get("input_sources"):
                try:
                    if any(identity(path) != expected for path, expected in row["input_sources"]):
                        row["status"] = "failed"
                except OSError:
                    row["status"] = "failed"
            if row.get("package_stopped") and row["key"].startswith("conso:"):
                job["children"].pop(row["key"], None)
            if row["status"] == "ready" or row.get("package_stopped"):
                try:
                    if any(identity(checked_destination(job["folder"], job["folder"] / path)) != expected for path, expected in row.get("collected", {}).items()):
                        row["status"] = "failed"
                except (ValueError, OSError):
                    row["status"] = "failed"
            stopped_row = row.pop("package_stopped", False)
            if row["status"] == "cancelled" and not stopped_row:
                continue
            if row["status"] == "cancelled":
                row["status"] = "waiting"
            if row.get("sources"):
                try:
                    changed = any(identity(path) != expected for path, expected in row["sources"])
                except OSError:
                    changed = True
                if changed:
                    row["status"] = "failed"
                    row.pop("sources", None)
                    job["children"].pop(row["key"], None)
                    row["notes"].append("A source changed; explicit retry will regenerate or revalidate this output.")
            if row["status"] not in {"ready", "cancelled"}:
                row["status"] = "waiting"
        job["children"].pop("annual", None)
        job.pop("available_files_only", None)
        job.pop("skip_portal_downloads", None)
        job.pop("package_table8a", None)
        job["stop_requested"] = False
        job["status"] = "running"
        job["task"] = asyncio.create_task(run(job), name="annual-package-retry")
        return response(job)


async def run(job: dict) -> None:
    from Application.processing.source_files.pdf_validation import pdf_validation_scope
    with pdf_validation_scope():
        await _run(job)


async def _run(job: dict) -> None:
    from Application.sidecar.preparation_producers import acquire_raw, downloadable_raw_cells, produce
    try:
        if any(key.startswith(("raw:", "conso:")) for key in job["rows"]):
            from Application.sidecar.downloads_runtime import get_downloads_runtime
            await get_downloads_runtime(job["root"]).sync_client(job["gstin_folder"])
        check_stop(job)
        cells = await asyncio.to_thread(missing_cells, job["selection"], job["root"], job["gstin_folder"])
        check_stop(job)
        job["missing"] = missing_labels(cells)
        if cells:
            actions = ["download_all", "proceed", "cancel"] if downloadable_raw_cells(cells) else ["proceed", "cancel"]
            action = await prompt(job, {"kind": "raw_missing", "missing_payload": job["missing"], "available_actions": actions})
            if action == "download_all":
                try:
                    pending = await acquire_raw(job, cells)
                    check_stop(job)
                    if pending:
                        action = await prompt(job, {
                            "kind": "raw_missing", "missing_payload": missing_labels(pending),
                            "message": "GST is still generating these ZIP files after a recheck.",
                            "available_actions": ["proceed", "cancel"],
                        })
                except StopRequested:
                    raise
                except Exception:
                    for slot in ("raw", "raw_recheck"):
                        if not job["children"].get(slot, {}).get("id"):
                            job["children"].pop(slot, None)
                    job["message"] = "Missing-return download could not finish. Checking available outputs."
            if action == "proceed":
                job["available_files_only"] = True
            if action == "cancel":
                for row in job["rows"].values():
                    if row["status"] != "ready":
                        row["status"] = "cancelled"
                job["status"] = "cancelled"
                job["message"] = cancellation_message(job, "cancelled")
                return
        from Application.sidecar.preparation_gstr9_workings import prepare as prepare_gstr9
        annual_prepared = False
        for key, row in job["rows"].items():
            check_stop(job)
            if row["status"] in {"ready", "cancelled", "blocked"}:
                continue
            await verify_binding(job)
            check_stop(job)
            if not annual_prepared and key.startswith(("portal:", "workings:")):
                await prepare_gstr9(job)
                annual_prepared = True
            job["message"] = row["label"]
            row["status"] = "running"
            try:
                if row.get("sources"):
                    await asyncio.to_thread(collect, job, key, row["sources"], row["collection_group"])
                elif key == ANNUAL_RECO_KEY:
                    from Application.sidecar.preparation_annual_reco import produce as produce_annual_reco
                    await produce_annual_reco(job)
                else:
                    await produce(job, key)
                check_stop(job)
            except StopRequested:
                raise
            except Exception:
                slot = "annual" if key.startswith("portal:") else key
                if key.startswith("conso:") and job["children"].get(key, {}).get("id"):
                    from Application.sidecar.preparation_producers import stop_conso
                    await stop_conso(job, job["children"][key])
                    job["children"].pop(key, None)
                if not job["children"].get(slot, {}).get("id"):
                    job["children"].pop(slot, None)
                row["status"] = "failed"
                row["message"] = "This output could not be completed. Retry after checking its sources."
            await asyncio.to_thread(write_summary, job)
            check_stop(job)
        cells = await asyncio.to_thread(missing_cells, job["selection"], job["root"], job["gstin_folder"])
        check_stop(job)
        job["missing"] = missing_labels(cells)
        states = {row["status"] for row in job["rows"].values()}
        issues = any(row.get("issues") for row in job["rows"].values())
        job["status"] = "complete" if states == {"ready"} and not cells and not issues else "completed_with_issues" if "ready" in states else "failed"
        if job["status"] == "complete":
            job["message"] = "Package complete."
        elif has_package_files(job):
            job["message"] = "Package incomplete. See individual outputs and Package_Summary.txt."
        else:
            job["message"] = "No package files were saved. See the individual output results."
    except StopRequested:
        for row in job["rows"].values():
            if row["status"] in {"waiting", "running", "blocked", "failed"}:
                row.update(status="cancelled", package_stopped=True, message="Stopped before this output was completed.")
    except asyncio.CancelledError:
        job["status"] = "cancelled"
        job["message"] = cancellation_message(job, "cancelled")
        raise
    except Exception:
        if not job.get("stop_requested"):
            job["status"] = "failed"
            job["message"] = "The package could not continue. Completed files have been kept. Retry when the source index and GST session are available."
    finally:
        if job.get("stop_requested"):
            from Application.sidecar.preparation_producers import settle_children
            await settle_children(job)
            for row in job["rows"].values():
                if row["status"] in {"waiting", "running", "blocked", "failed"}:
                    row.update(status="cancelled", package_stopped=True, message="Stopped before this output was completed.")
            message = cancellation_message(job, "stopped")
            # Publish a terminal summary before exposing terminal status.
            while True:
                try:
                    snapshot = {**job, "status": "cancelled"}
                    await asyncio.to_thread(write_summary, snapshot)
                    job["message"] = message
                    job["status"] = "cancelled"
                    break
                except Exception:
                    job["message"] = "Could not save the package summary. Retrying; check the destination is available."
                    await asyncio.sleep(2)
        else:
            if job["status"] not in ACTIVE:
                for row in job["rows"].values():
                    if row["status"] in {"waiting", "running"}:
                        row["status"] = "blocked"
                        if not row.get("message"):
                            row["message"] = ("This output was not completed because the package was cancelled."
                                              if job["status"] == "cancelled" else
                                              "This output was not completed because the package could not continue. See the package message for details.")
            await asyncio.to_thread(write_summary, job)


async def shutdown() -> None:
    tasks = [job["task"] for job in JOBS.values() if not job["task"].done()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
