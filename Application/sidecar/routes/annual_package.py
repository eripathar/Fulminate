"""Authorized client-bound annual package endpoints."""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from Application.security.authentication.routes import UserIdentity, current_user
from Application.security.authorization.service import require_client_access
from Application.sidecar.client_access import require_owned
from Application.sidecar.config import resolve_app_root, resolve_default_download_dir
from Application.sidecar.preparation_catalog import AnnualPackageAction, AnnualPackageSelection, AnnualPackageStart, catalog, validate_selection
from Application.sidecar import preparation_jobs
from Application.tool_runtime.client_directory import ClientDirectory

router = APIRouter(tags=["annual-package"])


async def binding(selection, user):
    require_client_access(user, selection.client_id)
    client = await ClientDirectory().by_id(selection.client_id)
    from Application.processing.clients.folders import choose_folder_name_for_client, is_valid_gstin
    from Application.business_workflows.private_destinations import checked_destination
    if not is_valid_gstin(client.gstin):
        raise HTTPException(422, "This client has no valid saved GST registration.")
    root = resolve_default_download_dir(resolve_app_root())
    folder = choose_folder_name_for_client(root, client.gstin, client.name)
    checked_destination(root, root / folder)
    try:
        items = validate_selection(selection)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return client, root, folder, items


def owned(job_id, user):
    job = preparation_jobs.JOBS.get(job_id)
    record = {"owner": job["owner"], "client_id": job["client"].client_id} if job else None
    require_owned(user, record, not_found="Package not found.")
    return job


@router.post("/jobs/{job_id}/gstr9-pdf")
async def upload_gstr9_pdf(job_id: str, prompt_id: str = Form(...), kind: str = Form(...),
                           file: UploadFile = File(...), user: UserIdentity = Depends(current_user)):
    import asyncio
    import uuid
    from Application.business_workflows.private_destinations import checked_destination
    from Application.sidecar.preparation_gstr9_workings import MAX_PDF_BYTES, PDF_KEYS, validate_pdf
    job = owned(job_id, user)
    if kind not in PDF_KEYS:
        raise HTTPException(422, "Choose a valid GSTR-9 PDF type.")
    async with job["lock"]:
        await preparation_jobs.verify_binding(job)
        prompt = job.get("prompt") or {}
        if job["status"] != "awaiting_input" or prompt.get("kind") != "gstr9_missing" or prompt.get("id") != prompt_id or kind not in prompt.get("missing_pdfs", []):
            raise HTTPException(409, "This PDF request has expired. Refresh the package.")
        if kind in job.setdefault("gstr9_uploaded", {}).setdefault(prompt_id, set()):
            raise HTTPException(409, "This PDF has already been selected. Continue to use it.")
        target_dir = checked_destination(job["client_root"], job["client_root"] / "2025-26" / "GSTR9")
        target_dir.mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex
        temporary = checked_destination(target_dir, target_dir / (token + ".partial"))
        target = checked_destination(target_dir, target_dir / (kind + "-" + token + ".pdf"))
        try:
            total = 0
            with temporary.open("xb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_PDF_BYTES:
                        raise ValueError("The PDF exceeds 25 MB.")
                    out.write(chunk)
            await asyncio.to_thread(validate_pdf, temporary, kind, job["client"].gstin)
            await preparation_jobs.verify_binding(job)
            temporary.replace(target)
            job["gstr9_uploaded"][prompt_id].add(kind)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422, "The PDF is invalid, has the wrong type or year, or does not match this client.") from None
        finally:
            temporary.unlink(missing_ok=True)
            await file.close()
    return {"accepted": True}


@router.get("/catalog")
async def outputs(_user: UserIdentity = Depends(current_user)):
    return {"fy": "2025-26", "outputs": catalog()}


@router.post("/prepare")
async def prepare(selection: AnnualPackageSelection, user: UserIdentity = Depends(current_user)):
    client, root, folder, items = await binding(selection, user)
    from Application.sidecar.preparation_sources import missing_cells, missing_labels
    from Application.sidecar.downloads_runtime import get_downloads_runtime
    if any(key.startswith(("raw:", "conso:")) for key in selection.outputs):
        await get_downloads_runtime(root).sync_client(folder)
    import asyncio
    cells = await asyncio.to_thread(missing_cells, selection, root, folder)
    return {"fy": "2025-26", "outputs": items, "missing": missing_labels(cells)}


@router.post("/start")
async def start(selection: AnnualPackageStart, user: UserIdentity = Depends(current_user)):
    client, root, folder, items = await binding(selection, user)
    return await preparation_jobs.start(selection, items, user, client, root, folder)


@router.get("/jobs/{job_id}")
async def status(job_id: str, user: UserIdentity = Depends(current_user)):
    return preparation_jobs.response(owned(job_id, user))


@router.get("/active/{client_id}")
async def active(client_id: str, user: UserIdentity = Depends(current_user)):
    require_client_access(user, client_id)
    jobs = [job for job in preparation_jobs.JOBS.values() if job["owner"] == user.user_id and job["client"].client_id == client_id]
    return {"job": preparation_jobs.response(jobs[-1]) if jobs else None}


@router.post("/jobs/{job_id}/action")
async def action(job_id: str, request: AnnualPackageAction, user: UserIdentity = Depends(current_user)):
    return await preparation_jobs.answer(owned(job_id, user), request)


@router.post("/jobs/{job_id}/retry")
async def retry(job_id: str, user: UserIdentity = Depends(current_user)):
    job = owned(job_id, user)
    current, _, folder, _ = await binding(job["selection"], user)
    if current.gstin != job["client"].gstin or current.gst_login_id != job["client"].gst_login_id or folder != job["gstin_folder"]:
        raise HTTPException(409, "The saved GST client changed. Start a new package.")
    return await preparation_jobs.retry(job)


@router.post("/jobs/{job_id}/stop")
async def stop(job_id: str, user: UserIdentity = Depends(current_user)):
    return await preparation_jobs.stop(owned(job_id, user))


@router.post("/jobs/{job_id}/open-folder")
async def open_folder(job_id: str, user: UserIdentity = Depends(current_user)):
    job = owned(job_id, user)
    from Application.business_workflows.private_destinations import checked_destination
    from Application.sidecar.folder_open import open_path_in_front
    from Application.sidecar.preparation_files import has_package_files
    folder = checked_destination(job["root"], job["folder"])
    if not has_package_files(job) or not folder.is_dir():
        raise HTTPException(404, "There is no saved annual package folder to open.")
    open_path_in_front(folder)
    return {"opened": True}
