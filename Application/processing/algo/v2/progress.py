"""Low-overhead plain-text progress reporting for the v2 reconciliation engine."""

from __future__ import annotations

import asyncio
import os
import sys
from time import perf_counter
from typing import Callable

from loguru import logger

from Application.mdlog import log_md

_HEARTBEAT_SECONDS = 2.0
_RATE_ALPHA = 0.35
_ETA_MIN_PAIRS = 1_000
MIN_AVAILABLE_MEMORY_BYTES = 1024 ** 3
# Opt-in per-run override for constrained machines; unset keeps the default reserve.
MEMORY_RESERVE_ENV = "FULMINATE_MIN_AVAILABLE_MEMORY_MIB"
_reserve_override_announced = False


MEMORY_STOP_AVAILABLE_MEMORY = "AVAILABLE_MEMORY"
MEMORY_STOP_CANDIDATE_PAIR_LIMIT = "CANDIDATE_PAIR_LIMIT"


class RecoMemorySafetyError(RuntimeError):
    """Raised before Windows memory pressure can terminate a reconciliation."""

    def __init__(self, message: str, *, reason: str | None = None) -> None:
        super().__init__(message)
        self.reason = reason


class RecoProgressReporter:
    """Emit bounded live progress without retaining row or candidate data."""

    def __init__(self, callback: Callable[[str], None] | None, *, clock: Callable[[], float] = perf_counter, stop_callback: Callable[[], bool] | None = None, match_count_baseline: tuple[int, int, int] = (0, 0, 0)) -> None:
        self._callback = callback
        self._clock = clock
        self._stop_callback = stop_callback
        self.match_count_baseline = match_count_baseline
        self._memory_enabled = callback is not None
        self._psutil = None
        self._memory_reserve_bytes = MIN_AVAILABLE_MEMORY_BYTES
        if (raw := os.getenv(MEMORY_RESERVE_ENV)) is not None:
            try:
                mib = int(raw)
                if mib <= 0:
                    raise ValueError
            except ValueError:
                raise ValueError(f"{MEMORY_RESERVE_ENV} must be a positive integer.") from None
            self._memory_reserve_bytes = mib * 1024 ** 2
            global _reserve_override_announced
            if not _reserve_override_announced:
                _reserve_override_announced = True
                print(f"Memory reserve set to {mib:,} MiB by {MEMORY_RESERVE_ENV} "
                      f"(default {MIN_AVAILABLE_MEMORY_BYTES // 1024**2:,} MiB).", file=sys.stderr)
        self._peak_rss = 0
        self._warned: set[str] = set()
        self._phase_name = ""
        self._phase_code = ""
        self._phase_started = 0.0
        self._stage_b_started = 0.0
        self._stage_b_last_emit = 0.0
        self._stage_b_last_pairs = 0
        self._stage_b_last_rate_at = 0.0
        self._stage_b_rate = 0.0
        self._stage_b_group_started = 0.0
        self._formatting_enabled = callback is not None
        self._minimal_started = 0.0
        self._minimal_last_emit = 0.0
        self._minimal_last_rate_at = 0.0
        self._minimal_last_checked = 0
        self._minimal_rate = 0.0

    @property
    def enabled(self) -> bool:
        return self._callback is not None

    def begin_phase(self, name: str, code: str) -> None:
        if not self.enabled:
            return
        self._phase_name = name
        self._phase_code = code
        self._phase_started = self._clock()
        self._emit(f"{name}\nStage elapsed: 0s")

    def finish_phase(self, *, extra: str = "") -> None:
        if not self.enabled or not self._phase_name:
            return
        elapsed = max(0.0, self._clock() - self._phase_started)
        details = [f"Stage elapsed: {self._duration(elapsed)}", "Status: complete"]
        if extra:
            details.append(extra)
        self._emit("\n".join([self._phase_name, *details]))
        self._benchmark(self._phase_code or "reco_phase", f"duration={elapsed:.2f}s")
        self._phase_name = ""
        self._phase_code = ""

    def start_stage_b(self, *, group_total: int, all_pair_total: int, confirmed_matches: int) -> None:
        if not self.enabled:
            return
        now = self._clock()
        self._phase_name = "Pass 1 · Stage B GSTIN matching"
        self._phase_code = "pass1_stage_b"
        self._stage_b_started = now
        self._stage_b_last_emit = now
        self._stage_b_last_rate_at = now
        self._stage_b_last_pairs = 0
        self._stage_b_rate = 0.0
        self._stage_b_group_total = group_total
        self._stage_b_all_total = all_pair_total
        self._stage_b_confirmed = confirmed_matches
        self._stage_b_group_index = 0
        self._stage_b_anchor_rows = 0
        self._stage_b_satellite_rows = 0
        self._stage_b_group_pairs = 0
        self._stage_b_group_processed = 0
        self._stage_b_all_processed = 0
        self._stage_b_anchor_prepared = 0

    def stage_b_group_started(self, *, group_index: int, anchor_rows: int, satellite_rows: int, group_pairs: int, all_pairs: int) -> None:
        if not self.enabled:
            return
        self._stage_b_group_index = group_index
        self._stage_b_anchor_rows = anchor_rows
        self._stage_b_satellite_rows = satellite_rows
        self._stage_b_group_pairs = group_pairs
        self._stage_b_group_processed = 0
        self._stage_b_all_processed = all_pairs
        self._stage_b_anchor_prepared = 0
        self._stage_b_group_started = self._clock()
        self._emit_stage_b(force=True)

    def stage_b_pair_scored(self) -> None:
        if not self.enabled:
            return
        self._stage_b_group_processed += 1
        self._stage_b_all_processed += 1

    def stage_b_anchor_prepared(self) -> None:
        if self.enabled:
            self._stage_b_anchor_prepared += 1

    def maybe_emit_stage_b(self) -> None:
        if not self.enabled:
            return
        now = self._clock()
        if now - self._stage_b_last_emit >= _HEARTBEAT_SECONDS:
            self._emit_stage_b(force=False, now=now)

    def stage_b_group_completed(self) -> None:
        if not self.enabled:
            return
        self._emit_stage_b(force=True)
        elapsed = max(0.0, self._clock() - self._stage_b_group_started)
        self._benchmark(
            "pass1_stage_b_group",
            f"group={self._stage_b_group_index}/{self._stage_b_group_total} | pairs={self._stage_b_group_processed}/{self._stage_b_group_pairs} | rate={self._stage_b_rate:.0f}/s | interval={elapsed:.2f}s",
        )

    def finish_stage_b(self) -> None:
        if not self.enabled:
            return
        self._emit_stage_b(force=True, complete=True)
        elapsed = max(0.0, self._clock() - self._stage_b_started)
        self._benchmark("pass1_stage_b", f"groups={self._stage_b_group_total} | pairs={self._stage_b_all_processed}/{self._stage_b_all_total} | duration={elapsed:.2f}s")
        self._phase_name = ""
        self._phase_code = ""

    def start_minimal_matching(self, *, anchor_rows: int, satellite_rows: int) -> None:
        """Start honest progress for the sparse-register fallback, not algo-v2 passes."""
        if not self.enabled:
            return
        now = self._clock()
        self._minimal_started = now
        self._minimal_last_emit = now
        self._minimal_last_rate_at = now
        self._minimal_last_checked = 0
        self._minimal_rate = 0.0
        self._minimal_anchor_total = anchor_rows
        self._minimal_satellite_total = satellite_rows
        self._minimal_anchor_processed = 0
        self._minimal_matches = 0
        self._minimal_candidates_checked = 0
        self._emit_minimal()

    def start_missing_identity(self, *, routes: int) -> None:
        if not self.enabled:
            return
        self._missing_routes = routes
        self._missing_route_index = 0

    def missing_identity_route_started(self, *, index: int, route: str, estimated_pairs: int) -> None:
        if not self.enabled:
            return
        if self._missing_route_index:
            self._emit_missing_identity()
        now = self._clock()
        self._missing_started = self._missing_last_emit = self._missing_last_rate_at = now
        self._missing_pairs = self._missing_last_pairs = 0
        self._missing_rate = 0.0
        self._missing_route_index, self._missing_route = index, route
        self._missing_estimated = max(0, estimated_pairs)
        self._emit_missing_identity()

    def missing_identity_pair_scored(self) -> None:
        if self.enabled:
            self._missing_pairs += 1

    def maybe_emit_missing_identity(self) -> None:
        if self.enabled and self._missing_route_index and self._clock() - self._missing_last_emit >= _HEARTBEAT_SECONDS:
            self._emit_missing_identity()

    def finish_missing_identity(self) -> None:
        if self.enabled and self._missing_route_index:
            self._emit_missing_identity(complete=True)

    def ensure_memory_reserve(self) -> None:
        try:
            if self._psutil is None:
                import psutil  # type: ignore[import-not-found]
                self._psutil = psutil
            available = int(self._psutil.virtual_memory().available)
            if available < self._memory_reserve_bytes:
                reserve = (f"{MIN_AVAILABLE_MEMORY_BYTES / 1024**3:g} GiB"
                           if self._memory_reserve_bytes == MIN_AVAILABLE_MEMORY_BYTES
                           else f"{self._memory_reserve_bytes // 1024**2:,} MiB")
                raise RecoMemorySafetyError(
                    f"Reconciliation stopped for memory safety. The system reported {available // 1024**2:,} MiB "
                    f"of available RAM, below the {reserve} reserve. "
                    "Close memory-heavy apps and try again.",
                    reason=MEMORY_STOP_AVAILABLE_MEMORY,
                )
        except RecoMemorySafetyError:
            raise
        except Exception as exc:
            self._warn_once("memory_guard", exc)

    def ensure_not_cancelled(self) -> None:
        if self._stop_callback and self._stop_callback():
            raise asyncio.CancelledError("Reconciliation cancelled by user")

    def stage_b_preflight_rejected(self, *, estimated_pairs: int, limit: int) -> None:
        message = "Stage B safety check\n" + f"Estimated pairs: {self._number(estimated_pairs)}\nLimit: {self._number(limit)}\nStatus: stopped before allocation"
        self._emit(message)
        self._benchmark("stage_b_safety", f"estimated_pairs={estimated_pairs} | limit={limit}")

    def _emit_missing_identity(self, *, complete: bool = False) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._missing_started)
        interval = max(0.0, now - self._missing_last_rate_at)
        delta = self._missing_pairs - self._missing_last_pairs
        if interval > 0 and delta > 0:
            rate = delta / interval
            self._missing_rate = rate if self._missing_rate <= 0 else (_RATE_ALPHA * rate + (1 - _RATE_ALPHA) * self._missing_rate)
            self._missing_last_pairs = self._missing_pairs
            self._missing_last_rate_at = now
        self._missing_last_emit = now
        lines = ["Pass 1 · Missing GSTIN matching", f"Route: {self._missing_route_index}/{self._missing_routes} · {self._missing_route}", f"Candidate pairs: {self._number(self._missing_pairs)} / {self._number(self._missing_estimated)}"]
        if self._missing_rate > 0:
            lines.append(f"Speed: {self._number(round(self._missing_rate))} pairs/sec")
        lines.extend(self._memory_lines())
        lines.append(f"Stage elapsed: {self._duration(elapsed)}")
        if complete:
            lines.append("Status: complete")
        self._emit("\n".join(lines))
        self._benchmark("missing_identity", f"route={self._missing_route_index}/{self._missing_routes} | pairs={self._missing_pairs}/{self._missing_estimated}")

    def minimal_anchor_completed(self, *, match_count: int, candidate_count: int) -> None:
        if not self.enabled:
            return
        self._minimal_anchor_processed += 1
        self._minimal_matches = match_count
        self._minimal_candidates_checked += max(0, int(candidate_count))
        now = self._clock()
        if now - self._minimal_last_emit >= _HEARTBEAT_SECONDS:
            self._emit_minimal(now=now)

    def finish_minimal_matching(self) -> None:
        if not self.enabled:
            return
        self._emit_minimal(complete=True)
        elapsed = max(0.0, self._clock() - self._minimal_started)
        self._benchmark(
            "minimal_indicator_matching",
            f"rows={self._minimal_anchor_processed}/{self._minimal_anchor_total} | candidates={self._minimal_candidates_checked} | maximum={self._minimal_anchor_total * self._minimal_satellite_total} | matches={self._minimal_matches} | duration={elapsed:.2f}s",
        )

    def _emit_minimal(self, *, complete: bool = False, now: float | None = None) -> None:
        if not self._formatting_enabled:
            return
        try:
            now = self._clock() if now is None else now
            checked = self._minimal_candidates_checked
            total = self._minimal_anchor_total * self._minimal_satellite_total
            interval = max(0.0, now - self._minimal_last_rate_at)
            delta = checked - self._minimal_last_checked
            if interval > 0 and delta > 0:
                instant_rate = delta / interval
                self._minimal_rate = instant_rate if self._minimal_rate <= 0 else (_RATE_ALPHA * instant_rate + (1 - _RATE_ALPHA) * self._minimal_rate)
                self._minimal_last_checked = checked
                self._minimal_last_rate_at = now
            self._minimal_last_emit = now
            lines = [
                "Minimal indicator matching",
                f"Rows: {self._number(self._minimal_anchor_processed)} / {self._number(self._minimal_anchor_total)}",
                f"Candidate rows evaluated: {self._number(checked)} (maximum {self._number(total)})",
                f"Matches found: {self._number(self._minimal_matches)}",
            ]
            if self._minimal_rate > 0:
                lines.append(f"Speed: {self._number(round(self._minimal_rate))} candidate rows/sec")
            lines.extend(self._memory_lines())
            elapsed = max(0.0, now - self._minimal_started)
            row_rate = self._minimal_anchor_processed / elapsed if elapsed > 0 else 0.0
            remaining_rows = max(0, self._minimal_anchor_total - self._minimal_anchor_processed)
            eta = ""
            if self._minimal_anchor_processed > 0 and row_rate > 0 and remaining_rows:
                eta = f" · Estimated remaining: {self._duration(remaining_rows / row_rate)}"
            lines.append(f"Stage elapsed: {self._duration(elapsed)}{eta}")
            if complete:
                lines.append("Status: complete")
            self._emit("\n".join(lines))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._formatting_enabled = False
            self._warn_once("formatting", exc)

    def _emit_stage_b(self, *, force: bool, complete: bool = False, now: float | None = None) -> None:
        if not self._formatting_enabled:
            return
        try:
            self._format_stage_b(force=force, complete=complete, now=now)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._formatting_enabled = False
            self._warn_once("formatting", exc)

    def _format_stage_b(self, *, force: bool, complete: bool = False, now: float | None = None) -> None:
        now = self._clock() if now is None else now
        elapsed = max(0.0, now - self._stage_b_started)
        interval = max(0.0, now - self._stage_b_last_rate_at)
        pair_delta = self._stage_b_all_processed - self._stage_b_last_pairs
        if interval > 0 and pair_delta > 0:
            instant_rate = pair_delta / interval
            self._stage_b_rate = instant_rate if self._stage_b_rate <= 0 else (_RATE_ALPHA * instant_rate + (1 - _RATE_ALPHA) * self._stage_b_rate)
            self._stage_b_last_pairs = self._stage_b_all_processed
            self._stage_b_last_rate_at = now
        self._stage_b_last_emit = now
        lines = [
            self._phase_name,
            f"GSTIN group: {self._stage_b_group_index}/{self._stage_b_group_total}",
            f"Rows: {self._number(self._stage_b_anchor_rows)} × {self._number(self._stage_b_satellite_rows)}",
            f"Group pairs: {self._number(self._stage_b_group_processed)} / {self._number(self._stage_b_group_pairs)}",
            f"All pairs: {self._number(self._stage_b_all_processed)} / {self._number(self._stage_b_all_total)}",
            f"Confirmed before Stage B: {self._number(self._stage_b_confirmed)}",
            f"Anchor rows prepared: {self._number(self._stage_b_anchor_prepared)}",
        ]
        if self._stage_b_rate > 0:
            lines.append(f"Speed: {self._number(round(self._stage_b_rate))} pairs/sec")
        memory = self._memory_lines()
        lines.extend(memory)
        eta = ""
        remaining = max(0, self._stage_b_all_total - self._stage_b_all_processed)
        if self._stage_b_all_processed >= _ETA_MIN_PAIRS and self._stage_b_rate > 0 and remaining:
            eta = f" · Estimated remaining: {self._duration(remaining / self._stage_b_rate)}"
        lines.append(f"Stage elapsed: {self._duration(elapsed)}{eta}")
        if complete:
            lines.append("Status: complete")
        self._emit("\n".join(lines))

    def _memory_lines(self) -> list[str]:
        if not self._memory_enabled:
            return []
        try:
            if self._psutil is None:
                import psutil  # type: ignore[import-not-found]
                self._psutil = psutil
            process = self._psutil.Process()
            rss = int(process.memory_info().rss)
            self._peak_rss = max(self._peak_rss, rss)
            available = int(self._psutil.virtual_memory().available)
            return [f"RAM: {self._gigabytes(rss)} GB · Peak: {self._gigabytes(self._peak_rss)} GB", f"Available system RAM: {self._gigabytes(available)} GB"]
        except Exception as exc:
            self._memory_enabled = False
            self._warn_once("memory", exc)
            return []

    def _emit(self, message: str) -> None:
        if self._callback is None:
            return
        try:
            self._callback(message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._warn_once("callback", exc)
            self._callback = None

    def _benchmark(self, code: str, details: str) -> None:
        try:
            log_md("info", f"BENCHMARK | {code} | {details}")
        except Exception as exc:
            self._warn_once("benchmark", exc)

    def _warn_once(self, subsystem: str, exc: Exception) -> None:
        if subsystem in self._warned:
            return
        self._warned.add(subsystem)
        logger.warning("Reco telemetry {} disabled after {}", subsystem, type(exc).__name__)

    @staticmethod
    def _number(value: int) -> str:
        number = str(abs(int(value)))
        if len(number) <= 3:
            grouped = number
        else:
            last_three = number[-3:]
            leading = number[:-3]
            groups: list[str] = []
            while leading:
                groups.append(leading[-2:])
                leading = leading[:-2]
            grouped = ",".join([*reversed(groups), last_three])
        return f"-{grouped}" if int(value) < 0 else grouped

    @staticmethod
    def _gigabytes(value: int) -> str:
        return f"{value / (1024 ** 3):.1f}"

    @staticmethod
    def _duration(seconds: float) -> str:
        whole = max(0, round(seconds))
        return f"{whole // 60}m {whole % 60}s" if whole >= 60 else f"{whole}s"


__all__ = ["MEMORY_STOP_AVAILABLE_MEMORY", "MEMORY_STOP_CANDIDATE_PAIR_LIMIT", "MIN_AVAILABLE_MEMORY_BYTES",
           "RecoMemorySafetyError", "RecoProgressReporter"]
