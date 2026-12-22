from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from typing import TypedDict


class BrowserRuntimeInstallJob(TypedDict):
    status: str
    message: str


class BrowserRuntimeInstallManager:
    """Owns the installer process and its one-at-a-time job state."""

    def __init__(self) -> None:
        self._jobs: dict[str, BrowserRuntimeInstallJob] = {}
        self._active_job_id: str | None = None
        self._process: subprocess.Popen | None = None
        self._tasks: dict[str, asyncio.Task] = {}

    def start(self) -> tuple[str, BrowserRuntimeInstallJob]:
        if self._active_job_id:
            return self._active_job_id, self._jobs[self._active_job_id]
        job_id = str(uuid.uuid4())
        job = {"status": "running", "message": "Downloading Playwright Chromium..."}
        self._jobs[job_id] = job
        self._active_job_id = job_id
        self._tasks[job_id] = asyncio.create_task(self._run(job_id))
        return job_id, job

    def get(self, job_id: str) -> BrowserRuntimeInstallJob | None:
        return self._jobs.get(job_id)

    async def cancel(self, job_id: str) -> BrowserRuntimeInstallJob | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if job["status"] == "running":
            # A completed process wins the race, even if its waiter has not run yet.
            if self._process is None or self._process.poll() is None:
                job.update(status="cancelling", message="Cancelling download...")
                if self._process is not None:
                    try:
                        await asyncio.to_thread(_terminate_process_tree, self._process)
                    except Exception:
                        job.update(status="running", message="Could not cancel the download. Try again.")
                        return job
        task = self._tasks.get(job_id)
        if task and job["status"] in ("cancelling", "running"):
            await asyncio.shield(task)
        return job

    async def _run(self, job_id: str) -> None:
        job = self._jobs[job_id]
        try:
            if job["status"] == "cancelling":
                job.update(status="cancelled", message="Download cancelled.")
                return
            env = os.environ.copy()
            env.setdefault("PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT", "1080000")
            self._process = subprocess.Popen(
                [sys.executable, "-m", "playwright", "install", "chromium"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                start_new_session=os.name != "nt",
            )
            process = self._process
            try:
                stdout, stderr = await asyncio.to_thread(process.communicate, timeout=1800)
            except subprocess.TimeoutExpired:
                await asyncio.to_thread(_terminate_process_tree, process)
                await asyncio.to_thread(process.communicate)
                job.update(status="error", message="Playwright Chromium download timed out. Try again on a stable connection.")
                return
            if process.returncode == 0:
                job.update(status="done", message="Playwright Chromium is ready.")
            elif job["status"] == "cancelling":
                job.update(status="cancelled", message="Download cancelled.")
            else:
                details = (stderr or stdout or "").strip().splitlines()
                job.update(status="error", message=details[-1].strip() if details else f"Playwright Chromium install failed with exit code {process.returncode}.")
        except Exception as exc:
            job.update(status="error", message=f"Could not run Playwright Chromium install: {exc}")
        finally:
            self._process = None
            if self._active_job_id == job_id:
                self._active_job_id = None
            self._tasks.pop(job_id, None)


def _terminate_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        result = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=15)
        if result.returncode and process.poll() is None:
            raise RuntimeError("Could not stop installer process tree")
    else:
        import signal
        os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=15)


_INSTALL_MANAGER = BrowserRuntimeInstallManager()


def get_browser_runtime_install_manager() -> BrowserRuntimeInstallManager:
    return _INSTALL_MANAGER
