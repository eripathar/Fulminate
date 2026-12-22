from __future__ import annotations

import asyncio
import multiprocessing as mp
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Dict

from loguru import logger

from Application.mdlog import log_md
from Application.processing.core import RecoRequest
from Application.sidecar.config import resolve_app_root
from Application.sidecar.models import RecoJobStatusResponse
from Application.sidecar.reco_job_store import RecoJobStore, TERMINAL_STATES
from Application.sidecar.reco_process_control import (
    bind_windows_job,
    close_process_resources,
    is_worker_alive,
    terminate_worker,
    reap_worker,
)
from Application.sidecar.reco_job_state import (
    append_completed,
    append_message,
    attach_available_actions,
    build_response,
    initial_message,
    message_identity,
)
from Application.sidecar.reco_worker import run_reco_worker
from Application.sidecar.temp_cleanup import temp_directory


GRACE_SECONDS = 1.5
TERMINAL_RETENTION_SECONDS = 2 * 60 * 60
TERMINAL_JOB_CAP = 50
_CANCELLED_MESSAGE = "Reco Cancelled."


class RecoJobManager:
    def __init__(self, runtime_root: Path | None = None, *, worker_target: Any = run_reco_worker) -> None:
        root = runtime_root or temp_directory("reco-jobs", resolve_app_root())
        from Application.sidecar.config import resolve_default_download_dir
        self.store = RecoJobStore(root, download_root=resolve_default_download_dir() if runtime_root is None else None)
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self._context = mp.get_context("spawn")
        self._lock = asyncio.Lock()
        self._active_job_id: str | None = None
        self._worker_target = worker_target

    async def startup(self) -> None:
        await asyncio.to_thread(self.store.recover_startup)

    async def start(
        self,
        request: RecoRequest,
        *,
        job_mode: str,
        installed_modules: Dict[str, bool], workspace_metadata: dict | None = None, workspace_stop=None,
    ) -> RecoJobStatusResponse:
        await self._prune()
        async with self._lock:
            await self._heal_active_slot_locked()
            if self._active_job_id is not None:
                raise RuntimeError("A reconciliation is already running.")

            job_id = str(uuid.uuid4())
            runtime_dir = self.store.create(job_id, Path(request.base_dir))
            receive_connection, send_connection = self._context.Pipe(duplex=False)
            start_event = self._context.Event()
            cancel_event = self._context.Event()
            process = self._context.Process(
                target=self._worker_target,
                args=(
                    request.model_dump(mode="json"),
                    str(job_mode),
                    start_event,
                    cancel_event,
                    send_connection,
                    str(runtime_dir),
                ),
                name=f"gst-reco-{job_id[:8]}",
            )
            initial = initial_message(job_mode)
            job: Dict[str, Any] = {
                "status": "running", **(workspace_metadata or {}),
                "workspace_activity_id": (workspace_metadata or {}).get("workspace_activity_id") or job_id,
                "gstin_folder": str(request.gstin_folder or ""),
                "download_root": str(Path(request.base_dir).resolve()),
                "portal_type": "GST",
                "messages": deque([initial], maxlen=100),
                "last_message": initial,
                "last_retained_message_identity": message_identity(initial),
                "result": None,
                "result_path": str(self.store.result_path(job_id)),
                "errors": [],
                "warnings": [],
                "available_actions": [],
                "stop": {"stop": False},
                "output_paths": [],
                "output_path": None,
                "started_at_monotonic": time.perf_counter(),
                "created_at_epoch": time.time(),
                "completed_at_epoch": None,
                "installed_modules": dict(installed_modules),
                "review_source_session_id": str((request.review_state or {}).get("review_session_id") or ""),
                "process": process,
                "connection": receive_connection,
                "start_event": start_event,
                "cancel_event": cancel_event,
                "job_object": None,
                "stop_task": None,
                "monitor_task": None,
                "cancel": lambda: (workspace_stop or self.stop)(job_id),
            }
            from Application.sidecar.reco_progress import initialize_reco_progress
            initialize_reco_progress(job, request, job_mode, self.jobs)
            self.jobs[job_id] = job
            self._active_job_id = job_id
            try:
                process.start()
                send_connection.close()
                bind_windows_job(job)
                start_event.set()
                job["monitor_task"] = asyncio.create_task(self._monitor(job_id))
            except Exception:
                try:
                    send_connection.close()
                    receive_connection.close()
                except Exception:
                    pass
                await reap_worker(job, terminate_first=True)
                if not is_worker_alive(job):
                    self._active_job_id = None
                    self.jobs.pop(job_id, None)
                    close_process_resources(job)
                    self.store.remove_runtime(job_id)
                raise

        self._log_event(f"Reco job queued | mode={job_mode}")
        return self.build_response(job_id)

    async def stop(self, job_id: str) -> RecoJobStatusResponse:
        job = self.jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        status = str(job.get("status") or "running")
        if status in TERMINAL_STATES:
            if status == "awaiting_input" or (status == "done" and job.get("workspace_mode") == "prepare"):
                job["status"] = "stopped"
                job["completed_at_epoch"] = time.time()
                job.update(result=None, errors=[], warnings=[], available_actions=[], output_path=None)
                self.append_message(job_id, _CANCELLED_MESSAGE)
                await asyncio.to_thread(self.store.remove_runtime, job_id)
            return self.build_response(job_id)
        if status == "stopping":
            return self.build_response(job_id)

        job["status"] = "stopping"
        job["stop"]["stop"] = True
        job["cancel_event"].set()
        self.append_message(job_id, "Stopping reconciliation...")
        self._log_event("Reco job stop requested")
        if job.get("stop_task") is None:
            job["stop_task"] = asyncio.create_task(self._escalate_stop(job_id))
        return await asyncio.to_thread(self.build_response, job_id)

    async def response(self, job_id: str) -> RecoJobStatusResponse:
        await self._prune()
        if job_id not in self.jobs:
            raise KeyError(job_id)
        return await asyncio.to_thread(self.build_response, job_id)

    async def shutdown(self) -> bool:
        active = [job_id for job_id, job in list(self.jobs.items()) if str(job.get("status")) in {"running", "stopping"}]
        for job_id in active:
            job = self.jobs.get(job_id)
            if job is None:
                continue
            job["stop"]["stop"] = True
            job["cancel_event"].set()
            terminate_worker(job)
        monitors = [job.get("monitor_task") for job in self.jobs.values() if job.get("monitor_task") is not None]
        if monitors:
            await asyncio.gather(*monitors, return_exceptions=True)
        terminal = [(job_id, str(job.get("status") or "")) for job_id, job in self.jobs.items() if not is_worker_alive(job)]
        await asyncio.to_thread(self.store.cleanup_shutdown, terminal)
        return not any(is_worker_alive(job) for job in self.jobs.values())

    def build_response(self, job_id: str) -> RecoJobStatusResponse:
        return build_response(job_id, self.jobs[job_id], self.store)

    def append_message(self, job_id: str, message: str) -> None:
        job = self.jobs.get(job_id)
        if job:
            append_message(job, message)

    async def _monitor(self, job_id: str) -> None:
        job = self.jobs[job_id]
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        connection = job["connection"]

        def read_messages() -> None:
            try:
                while True:
                    message = connection.recv()
                    if isinstance(message, dict):
                        loop.call_soon_threadsafe(queue.put_nowait, message)
            except (EOFError, OSError):
                pass
            except Exception:
                try:
                    loop.call_soon_threadsafe(queue.put_nowait, {"kind": "reader_error"})
                except RuntimeError:
                    pass
            finally:
                try:
                    loop.call_soon_threadsafe(queue.put_nowait, {"kind": "pipe_closed"})
                except RuntimeError:
                    pass

        reader = threading.Thread(target=read_messages, name=f"reco-pipe-{job_id[:8]}", daemon=True)
        job["reader_thread"] = reader
        reader.start()
        pending_status: str | None = None
        dead_since: float | None = None
        try:
            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=0.25)
                except asyncio.TimeoutError:
                    if is_worker_alive(job):
                        dead_since = None
                        continue
                    dead_since = dead_since or loop.time()
                    if loop.time() - dead_since >= 0.75:
                        break
                    continue
                kind = str(message.get("kind") or "")
                if kind == "progress":
                    self.append_message(job_id, str(message.get("message") or ""))
                elif kind == "output_path":
                    await asyncio.to_thread(
                        self._register_output,
                        job_id,
                        str(message.get("path") or ""),
                        bool(message.get("existed_before")),
                    )
                elif kind == "result_ready":
                    pending_status = await self._prepare_terminal_result(job_id)
                elif kind == "cancelled":
                    pending_status = "stopped"
                elif kind in ("error", "memory_safety_error"):
                    if bool(job["stop"].get("stop")):
                        pending_status = "stopped"
                    else:
                        phase = str(job.get("last_message") or "reconciliation").splitlines()[0]
                        job["errors"] = [message["message"] if kind == "memory_safety_error" else f"Reconciliation failed during {phase}."]
                        pending_status = "error"
                elif kind == "reader_error":
                    job["errors"] = ["Reconciliation worker messages could not be read."]
                    pending_status = "stopped" if bool(job["stop"].get("stop")) else "error"
                elif kind == "pipe_closed":
                    break
        except Exception as exc:
            logger.warning("Reco worker monitor failed: {}", type(exc).__name__)
            job["errors"] = ["Reconciliation job supervision failed."]
            pending_status = "stopped" if bool(job["stop"].get("stop")) else "error"
        finally:
            try:
                if not await reap_worker(job):
                    job["status"] = "stopping"
                    logger.warning("Reco worker files retained because termination is unconfirmed.")
                else:
                    if pending_status is None:
                        pending_status = "stopped" if bool(job["stop"].get("stop")) else "error"
                        if pending_status == "error" and not job["errors"]:
                            job["errors"] = ["Reconciliation worker exited unexpectedly."]
                    try:
                        await self._finish_terminal(job_id, pending_status)
                    except Exception as exc:
                        logger.warning("Reco job terminal cleanup failed: {}", type(exc).__name__)
                        job["status"] = pending_status
                        job["completed_at_epoch"] = time.time()
            finally:
                if not is_worker_alive(job):
                    try:
                        connection.close()
                    except Exception:
                        pass
                    try:
                        await asyncio.to_thread(reader.join, 1.0)
                    except Exception:
                        pass
                    close_process_resources(job)
                    async with self._lock:
                        if self._active_job_id == job_id:
                            self._active_job_id = None

    async def _prepare_terminal_result(self, job_id: str) -> str:
        job = self.jobs[job_id]
        payload = await asyncio.to_thread(self.store.load_result, job_id)
        attach_available_actions(payload, dict(job.get("installed_modules") or {}))
        if bool(job["stop"].get("stop")):
            return "stopped"
        await asyncio.to_thread(self.store.write_result, job_id, payload)
        service_status = str(payload.get("status") or "").strip().lower()
        if bool(job["stop"].get("stop")):
            return "stopped"
        job["warnings"] = list(payload.get("warnings") or [])
        job["available_actions"] = list(payload.get("available_actions") or [])
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        job["output_path"] = str((data or {}).get("output_path") or "") or None
        if service_status == "success":
            from Application.sidecar.completed_output_identity import capture_outputs
            paths = [*job.get("output_paths", []), job.get("output_path")]
            paths.extend(item.get("path") for item in payload.get("artifacts", []) if isinstance(item, dict))
            job["completed_output_identity"] = await asyncio.to_thread(capture_outputs, paths)
            await asyncio.to_thread(self.store.mark_terminal, job_id, "done", preserve_outputs=True)
            if bool(job["stop"].get("stop")):
                return "stopped"
            append_completed(job)
            return "done"
        if service_status == "awaiting_input":
            await asyncio.to_thread(self.store.mark_terminal, job_id, "awaiting_input", preserve_outputs=True)
            if bool(job["stop"].get("stop")):
                return "stopped"
            return "awaiting_input"
        job["errors"] = list(payload.get("errors") or []) or [str(payload.get("message") or "Reconciliation failed")]
        await asyncio.to_thread(self.store.mark_terminal, job_id, "error", preserve_outputs=False)
        return "error"

    async def _finish_terminal(self, job_id: str, status: str) -> None:
        job = self.jobs[job_id]
        if status == "stopped":
            await asyncio.to_thread(self.store.cleanup_outputs, job_id)
            job.update(result=None, errors=[], warnings=[], available_actions=[], output_path=None)
            self.append_message(job_id, _CANCELLED_MESSAGE)
            self._log_event("Reco job cancelled")
            await asyncio.to_thread(self.store.mark_terminal, job_id, "stopped", preserve_outputs=False)
        elif status == "error":
            await asyncio.to_thread(self.store.cleanup_outputs, job_id)
            try:
                await asyncio.to_thread(self.store.mark_terminal, job_id, "error", preserve_outputs=False)
            except Exception:
                pass
            self._log_event("Reco job failed")
        elif status == "done":
            source_session_id = str(job.get("review_source_session_id") or "")
            if source_session_id and source_session_id != job_id:
                await asyncio.to_thread(self.store.remove_runtime, source_session_id)
                self.jobs.pop(source_session_id, None)
            self._log_event("Reco job completed")
        job["status"] = status
        job["completed_at_epoch"] = time.time()

    async def _escalate_stop(self, job_id: str) -> None:
        await asyncio.sleep(GRACE_SECONDS)
        job = self.jobs.get(job_id)
        if job is not None and is_worker_alive(job):
            terminate_worker(job)

    def _register_output(self, job_id: str, raw_path: str, existed_before: bool = False) -> None:
        if not raw_path:
            return
        self.store.register_output(job_id, Path(raw_path), existed_before=existed_before)
        job = self.jobs.get(job_id)
        if job is not None and raw_path not in job["output_paths"]:
            job["output_paths"].append(raw_path)

    async def _heal_active_slot_locked(self) -> None:
        if self._active_job_id is None:
            return
        job = self.jobs.get(self._active_job_id)
        if job is None or is_worker_alive(job):
            return
        job_id = self._active_job_id
        if str(job.get("status") or "") in {"running", "stopping"}:
            stopped = bool((job.get("stop") or {}).get("stop"))
            try:
                await asyncio.to_thread(self.store.cleanup_outputs, job_id)
                await asyncio.to_thread(
                    self.store.mark_terminal,
                    job_id,
                    "stopped" if stopped else "error",
                    preserve_outputs=False,
                )
            except Exception as exc:
                logger.warning("Stale reco job cleanup failed: {}", type(exc).__name__)
            job["status"] = "stopped" if stopped else "error"
            job["completed_at_epoch"] = time.time()
            if not stopped:
                job["errors"] = ["Reconciliation worker exited unexpectedly."]
        process = job.get("process")
        if process is not None:
            try:
                await asyncio.to_thread(process.join, 0.0)
            except Exception:
                pass
        close_process_resources(job)
        self._active_job_id = None

    async def _prune(self) -> None:
        terminal = [
            (job_id, float(job.get("completed_at_epoch") or 0.0))
            for job_id, job in list(self.jobs.items())
            if str(job.get("status")) in TERMINAL_STATES and job.get("completed_at_epoch")
        ]
        removed = await asyncio.to_thread(
            self.store.prune,
            terminal,
            cutoff=time.time() - TERMINAL_RETENTION_SECONDS,
            cap=TERMINAL_JOB_CAP,
        )
        for job_id in removed:
            self.jobs.pop(job_id, None)

    @staticmethod
    def _log_event(message: str) -> None:
        logger.info(message)
        log_md("info", message)


reco_job_manager = RecoJobManager()
