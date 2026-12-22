from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.events import EVENT_JOB_SUBMITTED

from Application.tool_runtime.schedule_records import ScheduleRecord

TimerCallback = Callable[[str, int, datetime], Awaitable[None]]


class APSchedulerTimerAdapter:
    """APScheduler is a clock only; runtime state remains in SQLite."""

    def __init__(self, callback: TimerCallback) -> None:
        self.callback = callback
        self.scheduler = AsyncIOScheduler(timezone=timezone.utc)
        self._submitted_fire_times: dict[tuple[str, int], datetime] = {}
        self._revisions: dict[str, int] = {}
        self.on_identity_failure = None
        self.scheduler.add_listener(self._capture_fire_time, EVENT_JOB_SUBMITTED)

    def _capture_fire_time(self, event) -> None:
        times = tuple(getattr(event, "scheduled_run_times", ()) or ())
        if times:
            self._submitted_fire_times[(str(event.job_id), self._revisions.get(str(event.job_id), 0))] = times[-1].astimezone(timezone.utc)

    @staticmethod
    def trigger(record: ScheduleRecord) -> CronTrigger | DateTrigger:
        if record.trigger_kind == "date":
            return DateTrigger(run_date=datetime.fromisoformat(record.run_at))
        return CronTrigger.from_crontab(record.cron, timezone=ZoneInfo(record.timezone))

    async def start(self) -> None:
        if not self.scheduler.running:
            self.scheduler.start()

    async def close(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    async def upsert(self, record: ScheduleRecord) -> None:
        self._revisions[record.schedule_id] = record.revision
        self.scheduler.add_job(
            self._tick,
            trigger=self.trigger(record),
            id=record.schedule_id,
            replace_existing=True,
            kwargs={"schedule_id": record.schedule_id, "revision": record.revision},
            coalesce=True,
            max_instances=1,
            misfire_grace_time=3600 if record.misfire_policy == "run_once" else 1,
        )

    async def remove(self, schedule_id: str) -> None:
        self._revisions.pop(schedule_id, None)
        for key in tuple(self._submitted_fire_times):
            if key[0] == schedule_id:
                self._submitted_fire_times.pop(key, None)
        try:
            self.scheduler.remove_job(schedule_id)
        except Exception:
            pass

    async def _tick(self, schedule_id: str, revision: int) -> None:
        fire_time = self._submitted_fire_times.pop(
            (schedule_id, revision), None
        )
        if fire_time is None:
            if self.on_identity_failure is not None:
                await self.on_identity_failure(schedule_id, revision)
            raise RuntimeError("Scheduled fire time is unavailable; no dispatch was attempted.")
        await self.callback(schedule_id, revision, fire_time)

    def latest_missed_fire(
        self,
        record: ScheduleRecord,
        *,
        after: datetime,
        now: datetime,
    ) -> datetime | None:
        trigger = self.trigger(record)
        candidate = trigger.get_next_fire_time(None, after)
        latest: datetime | None = None
        iterations = 0
        while candidate is not None and candidate <= now and iterations < 10000:
            latest = candidate
            candidate = trigger.get_next_fire_time(candidate, candidate + timedelta(microseconds=1))
            iterations += 1
        return latest.astimezone(timezone.utc) if latest else None
