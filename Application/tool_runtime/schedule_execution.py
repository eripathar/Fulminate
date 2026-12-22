from __future__ import annotations

import asyncio
import sqlite3
from sqlalchemy.exc import DBAPIError
from datetime import datetime, timedelta, timezone
from typing import Any
from hashlib import sha256

from Application.mdlog import log_md

from Application.tool_runtime.contracts import DispatchReceipt, SubmissionAuthority, ToolCallProposal
from Application.tool_runtime.principal_access import human_principal, load_principal_access
from Application.tool_runtime.schemas import ClientTarget, ScheduleConflictInput
from Application.tool_runtime.schedule_access import OWNER_ACCESS_MESSAGE, OWNER_REQUIRED_MESSAGE
from Application.tool_runtime.schedule_records import ScheduleRecord

STARTUP_FAILURE_REASON = "Schedule paused because it could not be restored at startup. Review it before enabling."
SCHEDULING_UNAVAILABLE_MESSAGE = "Schedules are unavailable because saved schedules could not be restored. Restart Fulminate to try again."
# TODO(scheduling/catch-up): intentionally dormant, not an accidental omission.
# Do not enable this flag or reuse fire()/Run now for missed work. Catch-up needs
# revision-aware checkpoints excluding paused intervals/manual runs, exact fire
# identity and frozen periods, durable acknowledgement/skip, and fresh per-run
# review with bounded enumeration and explicit truncation. Standing consent
# must never make catch-up execute automatically.
# Preserve this deferred scope until that workflow is explicitly approved.
RUN_MISSED_SCHEDULES_ON_STARTUP = False
MAINTENANCE_INTERVAL_SECONDS = 30
MAINTENANCE_RETRY_SECONDS = (5, 15, 30, 60)
MAINTENANCE_UNAVAILABLE_MESSAGE = "Scheduled execution is paused because maintenance is unavailable. Fulminate will retry automatically."


class ScheduleExecutionMixin:
    async def initialize_schedule_recovery(self) -> None:
        try:
            await self.timer.start()
            schedules = await self.store.list(enabled_only=True)
        except sqlite3.Error:
            await self._mark_unavailable()
            return
        now = datetime.now(timezone.utc)
        for schedule in schedules:
            try:
                if not schedule.owner_id:
                    await self.store.pause_after_startup_failure(schedule.schedule_id, OWNER_REQUIRED_MESSAGE)
                    continue
                if schedule.trigger_kind == "manual":
                    continue
                if schedule.trigger_kind == "date" and datetime.fromisoformat(schedule.run_at) <= now:
                    await self.store.retire_one_time(schedule.schedule_id, schedule.revision)
                    continue
                if not await self.store.has_standing_grant(schedule.schedule_id, schedule.revision):
                    await self.store.pause_after_startup_failure(schedule.schedule_id, "Schedule paused because its authorization changed. Review and authorize it again.")
                    continue
                if RUN_MISSED_SCHEDULES_ON_STARTUP:
                    occurrences = await self.store.occurrences(schedule.schedule_id, 1)
                    after = datetime.fromisoformat(occurrences[0]["fire_time_utc"] if occurrences else schedule.created_at)
                    missed = self.timer.latest_missed_fire(schedule, after=after, now=now)
                    if RUN_MISSED_SCHEDULES_ON_STARTUP and missed and schedule.misfire_policy == "run_once":
                        await self.fire(schedule.schedule_id, schedule.revision, missed)
                await self.timer.upsert(schedule)
            except asyncio.CancelledError:
                raise
            except sqlite3.Error:
                await self._mark_unavailable()
                return
            except Exception as exc:
                try:
                    await self.store.pause_after_startup_failure(schedule.schedule_id, STARTUP_FAILURE_REASON)
                    await self.timer.remove(schedule.schedule_id)
                    reference = sha256(schedule.schedule_id.encode()).hexdigest()[:12]
                    log_md("warning", f"Schedule reference={reference} | startup_recovery=paused | category={type(exc).__name__}")
                except asyncio.CancelledError:
                    raise
                except sqlite3.Error:
                    await self._mark_unavailable()
                    return
        try:
            for occurrence in await self.store.recoverable_occurrences():
                await self.store.reconcile_submission(str(occurrence["occurrence_id"]))
        except asyncio.CancelledError:
            raise
        except sqlite3.Error:
            await self._mark_unavailable()
            return
        self._restoration_complete = True
        self._maintenance_task = asyncio.create_task(self._maintain(), name="schedule-maintenance")
        self._maintenance_task.add_done_callback(self._maintenance_stopped)

    async def _mark_unavailable(self) -> None:
        self.scheduling_available = False
        self.scheduling_unavailable_reason = SCHEDULING_UNAVAILABLE_MESSAGE
        log_md("warning", "Schedule startup recovery unavailable | category=database_error | recovery=restart_required")
        try:
            await self.timer.close()
        except Exception as exc:
            log_md("warning", f"Schedule timer cleanup incomplete | category={type(exc).__name__}")

    @property
    def safety_controls_available(self) -> bool:
        return self.scheduling_available and self._restoration_complete

    @property
    def execution_available(self) -> bool:
        return self.safety_controls_available and self.maintenance_healthy

    @property
    def availability_message(self) -> str:
        if not self.safety_controls_available:
            return self.scheduling_unavailable_reason or SCHEDULING_UNAVAILABLE_MESSAGE
        return "" if self.maintenance_healthy else MAINTENANCE_UNAVAILABLE_MESSAGE

    def ensure_safety_controls_available(self) -> None:
        if not self.safety_controls_available:
            raise RuntimeError(self.availability_message)

    def ensure_available(self) -> None:
        if not self.execution_available:
            raise RuntimeError(self.availability_message)

    async def resolve_conflict(self, request: ScheduleConflictInput) -> DispatchReceipt:
        occurrence = await self.store.occurrence(request.occurrence_id)
        if not occurrence:
            raise ValueError("Schedule conflict was not found.")
        blocker = ""
        if request.action != "skip":
            blocker = await self.store.active_run(str(occurrence["schedule_id"]), before_occurrence=request.occurrence_id)
        status = "skipped" if request.action == "skip" else "stopping" if request.action == "stop_and_review" and blocker else "conflict_waiting"
        changed = await self.store.transition_waiting(request.occurrence_id, status)
        if changed is None:
            current = await self.store.occurrence(request.occurrence_id)
            if current and current["status"] == "preparing":
                raise ValueError("This occurrence is already being prepared. Open the schedule to review or stop the run.")
            raise ValueError("This occurrence is no longer waiting. Open the schedule to review its current state.")
        if request.action == "skip":
            return DispatchReceipt(task_id="", status="completed", message="Occurrence skipped.")
        if status == "stopping":
            await self.runtime.cancel(blocker)
            return DispatchReceipt(task_id=blocker, status="working", message="Stopping the previous GST run...")
        return DispatchReceipt(task_id=blocker, status="working", message="The occurrence will be prepared for approval after the current run finishes.")
    async def approval_blocker(self, task_id: str) -> str:
        occurrence = await self.store.occurrence_for_run(task_id)
        if not occurrence:
            return ""
        return await self.store.active_run(str(occurrence["schedule_id"]), before_occurrence=str(occurrence["occurrence_id"]))
    async def owner_may_run(self, schedule: ScheduleRecord, client_ids) -> bool:
        """E8: the owner must still be an active account granted every client of this run."""
        # By design: revocation applies at step boundaries (L5), so this is checked
        # before each scheduled run; a run already executing finishes.
        if not schedule.owner_id:
            return False
        access = await asyncio.to_thread(
            load_principal_access, human_principal(schedule.owner_id), self.runtime.clients
        )
        return access is not None and access.allows(client_ids)

    async def _freeze_target(self, target: ClientTarget) -> tuple[ClientTarget, str]:
        if target.kind != "selection":
            if target.kind == "segment":
                members = await self.runtime.clients.segment_members(target.value)
                unique = tuple(dict.fromkeys(item.client_id for item in members))
            else:
                unique = ((await self.runtime.clients.resolve_exact(target.value)).client_id,)
            return ClientTarget(kind="selection", client_ids=unique), f"{len(unique)} unique clients"
        resolved: list[str] = []
        unavailable = 0
        for client_id in target.client_ids:
            try:
                resolved.append((await self.runtime.clients.by_id(client_id)).client_id)
            except Exception:
                unavailable += 1
        for segment_id in target.segment_ids:
            try:
                members = await self.runtime.clients.segment_members_by_id(segment_id)
                if not members:
                    unavailable += 1
                resolved.extend(item.client_id for item in members)
            except Exception:
                unavailable += 1
        unique = tuple(dict.fromkeys(resolved))
        if not unique:
            raise ValueError("No available clients remain in this schedule selection.")
        overlaps = len(resolved) - len(unique)
        parts = [f"{len(unique)} unique clients"]
        if overlaps:
            parts.append(f"{overlaps} overlaps removed")
        if unavailable:
            parts.append(f"{unavailable} unavailable selection{'s' if unavailable != 1 else ''}")
        return ClientTarget(kind="selection", client_ids=unique), " · ".join(parts)
    @staticmethod
    def _receipt_status(status: str) -> str:
        if status in {"reserved", "preparing", "conflict_waiting", "stopping", "queued", "running", "paused", "awaiting_approval"}:
            return "working"
        if status in {"action_required", "input_required"}:
            return "input_required"
        if status in {"succeeded", "completed_with_issues", "failed"}:
            return "failed" if status == "failed" else "completed"
        return status if status in {"working", "completed", "cancelled"} else "completed"
    def _next_fire(self, schedule: ScheduleRecord, after: datetime) -> datetime:
        trigger = self.timer.trigger(schedule)
        value = trigger.get_next_fire_time(after, after + timedelta(microseconds=1))
        return (value or after + timedelta(days=30)).astimezone(timezone.utc)
    async def _recover_occurrence(self, occurrence: dict[str, Any]) -> None:
        reference = sha256(str(occurrence["occurrence_id"]).encode()).hexdigest()[:12]
        log_md("info", f"Schedule occurrence={reference} | recovery=started")
        submission_started = False
        health_blocked = False
        try:
            health_blocked = not self.execution_available
            self.ensure_available()
            snapshot = __import__("json").loads(str(occurrence.get("snapshot_json", "{}")))
            if not snapshot.get("arguments"):
                raise ValueError("missing snapshot")
            schedule = await self._required(str(occurrence["schedule_id"]))
            original_revision = int(occurrence.get("revision", 0))
            is_cron = str(occurrence.get("occurrence_kind", "cron")) == "cron"
            if schedule.revision != original_revision or not await self.store.has_grant(schedule.schedule_id, original_revision):
                raise ValueError("The saved schedule revision is no longer authorized.")
            retired = await self.store.is_retired_one_time(schedule.schedule_id, original_revision, str(occurrence["fire_time_utc"]))
            if is_cron and ((not schedule.enabled and not retired) or not await self.store.has_standing_grant(schedule.schedule_id, original_revision)):
                raise ValueError("The schedule is paused.")
            prior = await self.runtime.store.find_task_by_source_request(
                f"{schedule.schedule_id}:{original_revision}:{occurrence['fire_time_utc']}", source="schedule"
            )
            if prior is not None:
                await self.store.reconcile_submission(str(occurrence["occurrence_id"]))
                return
            frozen_clients = tuple(dict(snapshot["arguments"].get("target") or {}).get("client_ids") or ())
            if not await self.owner_may_run(schedule, frozen_clients):
                raise ValueError(OWNER_ACCESS_MESSAGE)
            proposal = ToolCallProposal.create(
                tool_name=schedule.tool_ref.rsplit("@", 1)[0],
                tool_version=int(schedule.tool_ref.rsplit("@", 1)[1]),
                source="schedule",
                source_request_id=f"{schedule.schedule_id}:{original_revision}:{occurrence['fire_time_utc']}",
                arguments=snapshot["arguments"],
            )
            authority = SubmissionAuthority(
                source="schedule", approval_mode="auto", model_profile="schedule", schedule_grant=True,
                principal_id=human_principal(schedule.owner_id),
                standing_schedule_grant=is_cron and schedule.enabled,
                approval_expires_at=(
                    self._next_fire(schedule, datetime.fromisoformat(str(occurrence["fire_time_utc"]))).isoformat(timespec="seconds")
                    if is_cron else ""
                ),
            )
            health_blocked = not self.execution_available
            self.ensure_available()
            submission_started = True
            receipt = await self.runtime.submit(proposal, authority=authority)
            await self.store.complete_claim(str(occurrence["occurrence_id"]), receipt.task_id, receipt.status)
            # Receipts use "working" for both queued and pending approval work.
            # Keep the existing occurrence states used by overlap consolidation.
            await self.store.reconcile_submission(str(occurrence["occurrence_id"]))
        except BaseException as exc:
            # Only a definitely pre-submit transient failure can return to waiting.
            restore = not submission_started and (health_blocked or isinstance(exc, (sqlite3.Error, OSError, DBAPIError, asyncio.CancelledError)))
            try:
                await self._cleanup_recovery(occurrence, restore)
            except BaseException:
                self._pending_recovery_cleanup[str(occurrence["occurrence_id"])] = (occurrence, restore)
                self.maintenance_healthy = False
                self._publish_change()
                raise
            if isinstance(exc, (asyncio.CancelledError, sqlite3.Error, DBAPIError)):
                raise
            log_md("warning", f"Schedule occurrence={reference} | recovery=failed | category=preparation_or_dispatch_error")

    async def _cleanup_recovery(self, occurrence: dict[str, Any], restore: bool) -> None:
        if restore:
            await self.store.restore_waiting_claim(occurrence)
        else:
            await self.store.reconcile_submission(str(occurrence["occurrence_id"]))

    def _maintenance_stopped(self, task) -> None:
        if not task.cancelled() and task.exception() is not None:
            self.maintenance_healthy = False
            log_md("warning", "Schedule maintenance stopped | review=restart_required")
            self._publish_change()

    async def _maintain(self) -> None:
        failures = 0
        while True:
            try:
                await self._maintenance_iteration()
                if not getattr(self, "maintenance_healthy", True):
                    self.maintenance_healthy = True
                    self._publish_change()
                    self.runtime.dispatcher.notify()
                failures = 0
                await asyncio.sleep(MAINTENANCE_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.maintenance_healthy = False
                log_md("warning", f"Schedule maintenance unavailable | category={type(exc).__name__}")
                self._publish_change()
                delay = MAINTENANCE_RETRY_SECONDS[min(failures, len(MAINTENANCE_RETRY_SECONDS) - 1)]
                failures += 1
                await asyncio.sleep(delay)

    async def _maintenance_iteration(self) -> None:
        for occurrence_id, (claim, restore) in tuple(self._pending_recovery_cleanup.items()):
            await self._cleanup_recovery(claim, restore)
            del self._pending_recovery_cleanup[occurrence_id]
        # An unhealthy iteration probes storage and cleans up only. The outer
        # loop restores health; new preparation waits for its normal cadence.
        waiting = await self.store.waiting_occurrences()
        schedules = await self.store.list(enabled_only=True)
        if not self.maintenance_healthy:
            return
        now = datetime.now(timezone.utc)
        for occurrence in waiting:
            try:
                blocker = await self.store.active_run(str(occurrence["schedule_id"]), before_occurrence=str(occurrence["occurrence_id"]))
                if not blocker:
                    claim = await self.store.transition_waiting(str(occurrence["occurrence_id"]), "preparing")
                    if claim is not None:
                        await self._recover_occurrence(claim)
            except asyncio.CancelledError:
                raise
            except (sqlite3.Error, DBAPIError):
                raise
            except Exception:
                if self._pending_recovery_cleanup:
                    raise
                log_md("warning", "Schedule maintenance | category=conflict_recovery_error")
                continue
        for schedule in schedules:
            try:
                if not schedule.reminder_enabled:
                    continue
                if schedule.trigger_kind == "date":
                    fire = self.timer.trigger(schedule).get_next_fire_time(None, now)
                    if fire is None:
                        continue
                    fire = fire.astimezone(timezone.utc)
                else:
                    fire = self._next_fire(schedule, now - timedelta(seconds=1))
                due = fire - timedelta(minutes=schedule.reminder_minutes)
                if due <= now < fire:
                    created = await self.store.create_event(
                        schedule,
                        event_type="reminder",
                        fire_time_utc=fire.isoformat(timespec="seconds"),
                        due_at=due.isoformat(timespec="seconds"),
                        payload={"task_label": schedule.name},
                    )
                    if created:
                        self._publish_change()
            except asyncio.CancelledError:
                raise
            except (sqlite3.Error, DBAPIError):
                raise
            except Exception:
                log_md("warning", "Schedule maintenance | category=reminder_preparation_error")
                continue
