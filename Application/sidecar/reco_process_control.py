from __future__ import annotations

import asyncio
from typing import Any, Dict

from loguru import logger

from Application.sidecar.windows_job import WindowsJob


def is_worker_alive(job: Dict[str, Any]) -> bool:
    process = job.get("process")
    if process is None:
        return False
    try:
        return bool(process.is_alive())
    except (AssertionError, ValueError):
        return False


def bind_windows_job(job: Dict[str, Any]) -> None:
    job_object: WindowsJob | None = None
    try:
        job_object = WindowsJob.create()
        if job_object is None:
            return
        job_object.assign(int(job["process"].pid))
        job["job_object"] = job_object
    except Exception as exc:
        logger.warning("Reco worker Job Object assignment unavailable: {}", type(exc).__name__)
        if job_object is not None:
            job_object.close()
        job["job_object"] = None


def terminate_worker(job: Dict[str, Any]) -> None:
    job_object = job.get("job_object")
    if job_object is not None:
        try:
            job_object.terminate()
            return
        except Exception:
            logger.warning("Windows Job Object termination failed; using direct process termination")
    process = job.get("process")
    if process is not None and is_worker_alive(job):
        process.terminate()


def close_process_resources(job: Dict[str, Any]) -> None:
    if is_worker_alive(job):
        return
    job_object, job["job_object"] = job.get("job_object"), None
    if job_object is not None:
        try:
            job_object.close()
        except Exception:
            pass
    process = job.get("process")
    if process is not None:
        try:
            process.close()
        except Exception:
            pass


async def reap_worker(job: Dict[str, Any], *, terminate_first: bool = False) -> bool:
    """Keep the existing grace periods; a termination request is not proof of exit."""
    try:
        if terminate_first:
            terminate_worker(job)
        await asyncio.to_thread(job["process"].join, 1.0)
    except Exception as exc:
        logger.warning("Reco worker reap failed: {}", type(exc).__name__)
    if not terminate_first and is_worker_alive(job):
        try:
            terminate_worker(job)
            await asyncio.to_thread(job["process"].join, 1.0)
        except Exception as exc:
            logger.warning("Reco worker forced reap failed: {}", type(exc).__name__)
    return not is_worker_alive(job)
