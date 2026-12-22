from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path


def open_path_in_front(target: Path, *, select_file: bool = False) -> str:
    target = Path(target).expanduser()
    if select_file:
        try:
            if os.name == "nt" and target.is_file():
                _select_file_in_explorer(target.absolute())
                return ""
            if sys.platform == "darwin" and target.is_file():
                subprocess.run(["open", "-R", str(target.absolute())], check=True, capture_output=True, timeout=5)
                return ""
        except (ImportError, OSError, subprocess.SubprocessError):
            # Opening the folder is still useful if native selection is unavailable.
            pass
        target = target.parent

    candidate = target.resolve()
    if not (candidate.is_dir() if select_file else candidate.exists()):
        raise FileNotFoundError(f"Path does not exist: {candidate}")

    launch_target = candidate if candidate.is_dir() else candidate.parent
    if os.name != "nt":
        if sys.platform == "darwin":
            command = ["open", str(launch_target)]
        else:
            command = ["xdg-open", str(launch_target)]
        subprocess.Popen(command)
        return ""

    # Explorer remains the desired foreground window; do not bring the GST browser back.
    subprocess.Popen(["explorer", str(launch_target)])
    _focus_explorer_window()
    return ""


def open_file_with_default(target: Path) -> str:
    """Open a file in the operating system's configured application."""
    candidate = Path(target).expanduser().resolve()
    if not candidate.is_file():
        raise FileNotFoundError(f"File does not exist: {candidate}")

    if os.name == "nt":
        os.startfile(str(candidate))
        return ""
    if os.name == "posix":
        command = ["open", str(candidate)] if sys.platform == "darwin" else ["xdg-open", str(candidate)]
        subprocess.Popen(command)
        return ""
    raise OSError("Opening files is not supported on this platform.")


def _select_file_in_explorer(path: Path) -> None:
    import pythoncom
    from win32com.shell import shell

    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        try:
            item_id, _ = shell.SHParseDisplayName(str(path), 0)
            # With no child IDs, Explorer selects this item in its parent folder.
            shell.SHOpenFolderAndSelectItems(item_id, ())
        finally:
            pythoncom.CoUninitialize()
    except pythoncom.com_error as exc:
        raise OSError("Windows could not select the file in File Explorer.") from exc


def _focus_explorer_window() -> None:
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        explorer_pid = _find_explorer_pid(kernel32)
        if explorer_pid == 0:
            return

        found = {"hwnd": None}

        def _callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != explorer_pid:
                return True
            found["hwnd"] = hwnd
            return False

        user32.EnumWindows(EnumWindowsProc(_callback), 0)
        hwnd = found["hwnd"]
        if hwnd:
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
            return
    except Exception:
        pass

    # Fallback: best-effort activate any Explorer window after it appears.
    for _ in range(10):
        try:
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    "$ws = New-Object -ComObject WScript.Shell; $null = $ws.AppActivate('File Explorer')",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            return
        except Exception:
            time.sleep(0.1)


def _find_explorer_pid(kernel32) -> int:
    try:
        output = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-Process explorer -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Id)",
            ],
            text=True,
        ).strip()
        return int(output) if output.isdigit() else 0
    except Exception:
        return 0
