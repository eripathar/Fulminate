"""Safety checks for candidate work outside the configurable Stage B limit."""
from __future__ import annotations

from .progress import MEMORY_STOP_CANDIDATE_PAIR_LIMIT, RecoMemorySafetyError, RecoProgressReporter


PURCHASE_CANDIDATE_PAIR_LIMIT = 4_000_000
CANDIDATE_CHECK_INTERVAL = 256


class CandidateBudget:
    def __init__(self, stage: str, progress: RecoProgressReporter | None = None) -> None:
        self.stage = stage
        self.progress = progress if progress is not None else RecoProgressReporter(None)
        self._reserved = 0

    def reserve(self, pairs: int) -> None:
        if not pairs:
            return
        first_batch = self._reserved == 0
        self._reserved += pairs
        if self._reserved > PURCHASE_CANDIDATE_PAIR_LIMIT:
            raise RecoMemorySafetyError(
                f"{self.stage} requires {self._reserved:,} candidate pairs, "
                f"above the safe run limit of {PURCHASE_CANDIDATE_PAIR_LIMIT:,}.",
                reason=MEMORY_STOP_CANDIDATE_PAIR_LIMIT,
            )
        if first_batch:
            self.checkpoint()

    def checkpoint(self) -> None:
        self.progress.ensure_not_cancelled()
        self.progress.ensure_memory_reserve()
