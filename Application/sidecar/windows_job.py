from __future__ import annotations

import asyncio
import os
import subprocess
from dataclasses import dataclass
from typing import Any


@dataclass
class WindowsJob:
    """Own a kill-on-close Windows Job Object for one worker process."""

    handle: Any

    @classmethod
    def create(cls) -> "WindowsJob | None":
        if os.name != "nt":
            return None
        import win32job

        handle = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(
            handle,
            win32job.JobObjectExtendedLimitInformation,
        )
        basic = dict(info.get("BasicLimitInformation") or {})
        basic["LimitFlags"] = int(basic.get("LimitFlags") or 0) | int(
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        info["BasicLimitInformation"] = basic
        win32job.SetInformationJobObject(
            handle,
            win32job.JobObjectExtendedLimitInformation,
            info,
        )
        return cls(handle=handle)

    def assign(self, pid: int) -> None:
        import win32api
        import win32con
        import win32job

        rights = int(win32con.PROCESS_SET_QUOTA) | int(win32con.PROCESS_TERMINATE)
        process_handle = win32api.OpenProcess(rights, False, int(pid))
        try:
            win32job.AssignProcessToJobObject(self.handle, process_handle)
        finally:
            process_handle.Close()

    def terminate(self, exit_code: int = 1) -> None:
        if self.handle is None:
            return
        import win32job

        win32job.TerminateJobObject(self.handle, int(exit_code))

    def start(self, executable: str, *args: str, cwd: str | None = None,
              env: dict[str, str] | None = None) -> "WindowsJobProcess":
        import win32con
        import win32process

        process, thread, pid, _ = win32process.CreateProcess(
            executable, subprocess.list2cmdline([executable, *args]), None, None, False,
            win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW, env, cwd,
            win32process.STARTUPINFO(),
        )
        try:
            self.assign(pid)
            win32process.ResumeThread(thread)
        except BaseException:
            win32process.TerminateProcess(process, 1)
            process.Close()
            raise
        finally:
            thread.Close()
        return WindowsJobProcess(self, process)

    def close(self) -> None:
        if self.handle is not None:
            self.handle.Close()
            self.handle = None


@dataclass
class WindowsJobProcess:
    job: WindowsJob
    handle: Any

    @property
    def running(self) -> bool:
        import win32event

        return self.handle is not None and win32event.WaitForSingleObject(self.handle, 0) == win32event.WAIT_TIMEOUT

    @property
    def pid(self) -> int:
        import win32process

        return win32process.GetProcessId(self.handle)

    def close(self) -> None:
        import win32event

        if self.handle is None:
            return
        self.job.close()
        if win32event.WaitForSingleObject(self.handle, 5000) != win32event.WAIT_OBJECT_0:
            raise OSError("The managed process did not stop.")
        self.handle.Close()
        self.handle = None


async def wait_for_process_exit(timeout: float, task: asyncio.Task | None,
                                *processes: WindowsJobProcess | None) -> None:
    """Wake the existing lifecycle monitor promptly if any owned listener exits."""
    clock = asyncio.get_running_loop().time
    deadline = clock() + timeout
    while (remaining := deadline - clock()) > 0:
        if (task is not None and task.done()) or any(p is not None and not p.running for p in processes):
            return
        await asyncio.sleep(min(remaining, 0.1))
