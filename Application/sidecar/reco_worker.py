from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from Application.mdlog import init_run_logger
from Application.processing.core import RecoRequest
from Application.sidecar.reco_job_store import RecoJobStore
from Application.processing.reco.common.review_snapshot import (
    REVIEW_DATABASE_NAME,
    ReviewSessionMismatchError,
    materialize_review_payload,
    review_request_fingerprint,
)
from Application.sidecar.tally_import_store import tally_import_store


def run_reco_worker(
    request_payload: dict[str, Any],
    job_mode: str,
    start_event: Any,
    cancel_event: Any,
    connection: Any,
    runtime_dir: str,
) -> None:
    """Spawn-safe entrypoint for one reconciliation job."""

    memory_errors: tuple[type[Exception], ...] = ()
    try:
        start_event.wait()
        if cancel_event.is_set():
            connection.send({"kind": "cancelled"})
            return
        from Application.processing.services import prepare_reco_service, run_reco_service
        from Application.processing.algo.v2.progress import RecoMemorySafetyError

        memory_errors = (RecoMemorySafetyError,)

        request = RecoRequest.model_validate(request_payload)
        if request.purchase_import_ref and not request.purchase_rows:
            request = request.model_copy(update={
                "purchase_rows": tally_import_store.load_rows(request.purchase_import_ref),
            })
        init_run_logger(request.base_dir)
        runtime_path = Path(runtime_dir)
        store = RecoJobStore(runtime_path.parent)
        job_id = runtime_path.name

        def progress(message: str) -> None:
            if cancel_event.is_set():
                raise asyncio.CancelledError("Reco cancelled by user")
            connection.send({"kind": "progress", "message": str(message)})

        def register_output(path: Path, *, existed_before: bool | None = None) -> None:
            output_path = Path(path).resolve()
            if existed_before is None:
                existed_before = output_path.exists()
            store.register_output(job_id, output_path, existed_before=existed_before)
            connection.send(
                {
                    "kind": "output_path",
                    "path": str(output_path),
                    "existed_before": existed_before,
                }
            )

        kwargs: dict[str, Any] = {
            "progress_callback": progress,
            "stop_callback": cancel_event.is_set,
        }
        service = prepare_reco_service if job_mode == "prepare" else run_reco_service
        if job_mode == "annual_package":
            from Application.processing.reco.annual_8a_2b.service import run_8a_vs_2b_service

            service = run_8a_vs_2b_service
            kwargs["output_dir"] = runtime_path / "outputs"
        if job_mode == "run" and request.reco_kind.strip().lower() == "purchase_vs_2b":
            kwargs["output_path_callback"] = register_output
        prepared_fingerprint = (
            review_request_fingerprint(request)
            if job_mode == "prepare" and request.reco_kind == "purchase_vs_2b" else None
        )
        from Application.processing.source_files.xlsx_workbook import export_staging_callback

        def register_export(path: Path, *, published: bool, staged_workbook: Path | None = None) -> None:
            if published:
                register_output(path, existed_before=False)
            else:
                store.register_output(job_id, path, existed_before=False, staged_workbook=staged_workbook)

        staging_token = export_staging_callback.set(register_export if job_mode == "run" else None)
        try:
            result = service(request, **kwargs)
        finally:
            export_staging_callback.reset(staging_token)
        if cancel_event.is_set():
            connection.send({"kind": "cancelled"})
            return
        if str(result.status.value).lower() == "awaiting_input" and result.data is not None:
            current_fingerprint = review_request_fingerprint(request)
            if prepared_fingerprint is not None and prepared_fingerprint != current_fingerprint:
                raise ReviewSessionMismatchError("Reconciliation inputs changed during preparation. Prepare it again.")
            snapshot_holder = {"data": {"review_state": result.data.review_state}}
            materialize_review_payload(
                snapshot_holder,
                runtime_path / REVIEW_DATABASE_NAME,
                session_id=job_id,
                request_fingerprint=current_fingerprint,
            )
            compact_state = snapshot_holder["data"]["review_state"]
            result.data.review_state = compact_state
            if isinstance(result.data.details.get("review_state"), dict):
                result.data.details["review_state"] = compact_state
        payload = result.model_dump(mode="json")
        result_path = runtime_path / "result.json"
        temporary = result_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        temporary.replace(result_path)
        connection.send({"kind": "result_ready"})
    except asyncio.CancelledError:
        try:
            connection.send({"kind": "cancelled"})
        except Exception:
            pass
    except BaseException as exc:
        try:
            if isinstance(exc, memory_errors):
                connection.send({"kind": "memory_safety_error", "message": str(exc)})
            else:
                message = str(exc) if isinstance(exc, ReviewSessionMismatchError) else "Reconciliation worker failed."
                connection.send({"kind": "error", "message": message})
        except Exception:
            pass
    finally:
        try:
            connection.close()
        except Exception:
            pass
