"""Clientless PDF utility over private uploads and owned output handles."""
from Application.storage_paths import processing_temp
from pathlib import Path
import asyncio
import hmac
from Application.sidecar.config import resolve_default_download_dir

from Application.sidecar.remote_uploads import WorkflowUploadPolicy
from Application.sidecar.remote_permissions import TransferError
from Application.sidecar.remote_portal import portal_operations

WORKFLOW = "pdf-password"


def pdf_policy(root: Path) -> WorkflowUploadPolicy:
    # Read existing utility policy and lock; never call its HTTP handlers.
    from Application.sidecar.routes.utilities import MAX_PDF_FILES, MAX_PDF_FILE_BYTES, MAX_PDF_BATCH_BYTES
    return WorkflowUploadPolicy(WORKFLOW, processing_temp("remote-inputs"),
        frozenset({".pdf"}), MAX_PDF_FILES, MAX_PDF_FILE_BYTES, MAX_PDF_BATCH_BYTES)


def pdf_defaults() -> dict:
    policy = pdf_policy(Path("."))
    return {"max_files": policy.max_files, "max_file_bytes": policy.max_file_bytes,
            "max_batch_bytes": policy.max_total_bytes, "local_sidecar_only": False}


async def execute_pdf(services, context, upload_id: str, password: str, root: Path) -> dict:
    task = asyncio.create_task(_execute_pdf(services, context, upload_id, password, root))
    portal_operations(services).track(task)
    return await asyncio.shield(task)


async def _execute_pdf(services, context, upload_id: str, password: str, root: Path) -> dict:
    from Application.sidecar.routes.utilities import _UTILITY_LOCK
    from Application.utilities.pdf_passwords import PdfPasswordInput, remove_pdf_passwords
    if not password.strip():
        raise TransferError("Enter the PDF password.")
    if _UTILITY_LOCK.locked():
        raise TransferError("Another PDF password-removal batch is already running.")
    async with _UTILITY_LOCK:
        def operation(paths):
            # Passwords are passed only to execution, never stored in retry selections.
            output_root = resolve_default_download_dir(root)
            output_dir = output_root / "PDFdecrypt"
            batch = remove_pdf_passwords([PdfPasswordInput(key, path, path.name)
                for key, path in paths.items()], password, output_dir=output_dir, replace_originals=False)
            results = []
            outputs = []
            for item in batch.results:
                descriptor = None
                if item.output_path is not None and item.status != "failed":
                    descriptor = services.outputs.publish(context, upload_id,
                        output_root, item.output_path, media_type="application/pdf").descriptor()
                    outputs.append(descriptor)
                results.append({"selection_id": item.selection_id, "display_name": item.display_name,
                    "status": item.status, "error_code": item.error_code, "message": item.message,
                    "output": descriptor, "browser_file_name": descriptor["filename"] if descriptor else None})
            return {"total": batch.total, "unlocked": batch.unlocked,
                    "already_unlocked": batch.already_unlocked, "failed": batch.failed,
                    "results": results, "outputs": outputs, "folder_count": 0, "open_target": None}
        selection = {"operation": WORKFLOW, "password_binding": hmac.digest(
            services.permissions._secret, password.encode("utf-8"), "sha256").hex()}
        return await services.execute(context, upload_id, WORKFLOW, selection, operation)
