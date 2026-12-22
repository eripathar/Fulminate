from __future__ import annotations

from datetime import datetime
from pathlib import Path
from time import perf_counter
from contextlib import contextmanager
import threading
from threading import RLock
from typing import Optional


class MarkdownRunLogger:
    def __init__(self):
        self._lock = RLock()
        self._log_file: Optional[Path] = None
        self._phase_starts: dict[tuple[int, str], float] = {}

    def start(self, base_dir: Path) -> Path:
        from Application.storage_paths import checked_path

        return self.start_in(checked_path(base_dir, "Logs"))

    def start_in(self, logs_dir: Path) -> Path:
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        with self._lock:
            seq = 1
            while True:
                candidate = logs_dir / f"run_{stamp}_{seq:03d}.md"
                try:
                    with candidate.open("x", encoding="utf-8") as file:
                        file.write(
                            "# Fulminate Run Log\n\n"
                            f"- Started: {datetime.now().isoformat(timespec='seconds')}\n"
                            "- Sensitive fields are intentionally excluded\n\n"
                        )
                except FileExistsError:
                    seq += 1
                    continue
                self._log_file = candidate
                return candidate

    def _write(self, text: str):
        if not self._log_file:
            return
        with self._lock:
            with self._log_file.open("a", encoding="utf-8") as f:
                f.write(text + "\n")

    def log(self, level: str, message: str):
        timestamp = datetime.now().strftime("%H:%M:%S")
        safe = self._sanitize(message)
        self._write(f"- [{timestamp}] **{level.upper()}**: {safe}")

    def log_block(self, level: str, title: str, markdown: str):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self._write("")
        self._write(f"## [{timestamp}] {self._sanitize(title)}")
        for line in str(markdown).splitlines():
            self._write(self._sanitize(line))
        self._write("")

    def phase_start(self, name: str):
        timestamp = datetime.now().strftime("%H:%M:%S")
        safe = self._sanitize(name)
        key = (threading.get_ident(), safe)
        with self._lock:
            self._phase_starts[key] = perf_counter()
        self._write(f"- [{timestamp}] **PHASE**: START {safe}")

    def phase_end(self, name: str, *, outcome: str = "completed"):
        timestamp = datetime.now().strftime("%H:%M:%S")
        safe = self._sanitize(name)
        key = (threading.get_ident(), safe)
        with self._lock:
            started_at = self._phase_starts.pop(key, None)
        if started_at is None:
            self._write(f"- [{timestamp}] **PHASE**: {outcome.upper()} {safe}")
            return
        elapsed = perf_counter() - started_at
        self._write(f"- [{timestamp}] **PHASE**: {outcome.upper()} {safe} | duration={elapsed:.2f}s")

    @staticmethod
    def _sanitize(message: str) -> str:
        m = str(message)
        low = m.lower()
        if "password" in low:
            return "[redacted password-related message]"
        if "gstin" in low:
            return "[redacted gstin-related message]"
        return m


_RUN_LOGGER = MarkdownRunLogger()


def init_run_logger(base_dir: Path) -> Path:
    return _RUN_LOGGER.start(base_dir)


def init_run_logger_in(logs_dir: Path) -> Path:
    return _RUN_LOGGER.start_in(logs_dir)


def log_md(level: str, message: str):
    _RUN_LOGGER.log(level, message)


def log_md_block(level: str, title: str, markdown: str):
    _RUN_LOGGER.log_block(level, title, markdown)


def log_phase_start(name: str):
    _RUN_LOGGER.phase_start(name)


def log_phase_end(name: str, *, outcome: str = "completed"):
    _RUN_LOGGER.phase_end(name, outcome=outcome)


@contextmanager
def log_timed_phase(name: str):
    log_phase_start(name)
    try:
        yield
    except BaseException:
        log_phase_end(name, outcome="failed")
        raise
    else:
        log_phase_end(name, outcome="completed")
