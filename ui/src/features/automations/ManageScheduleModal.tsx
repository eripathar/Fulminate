import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { CalendarClock, Check, ChevronLeft, ChevronRight, Play, Trash2, X } from "lucide-react";
import { fetchClients, fetchSegmentCatalog } from "../clients/api";
import type { ClientRecord, SegmentCatalogItem } from "../clients/records";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { runUiTool, type ScheduleEvent, type ScheduleOccurrence, type ScheduleRecord } from "./api";
import { DEFAULT_RECURRENCE, cronToDraft, describeScheduleTrigger, recurrenceToTrigger, type RecurrenceDraft } from "./scheduleRecurrence";
import { useAppStatus } from "../../app/status/AppStatusContext";
import { reportScheduleFeedback } from "./scheduleFeedback";
import { NotificationsStep, ReviewStep, TaskAndClientsStep, TriggerStep } from "./ScheduleWizardSteps";
import type { SelectedScheduleTask } from "./ScheduleTaskSelector";

export function ManageScheduleModal({ schedule, occurrences, events, schedulingAvailable, schedulingMessage, onClose, onChanged, onDeleted, onViewOccurrence }: {
  schedule: ScheduleRecord; occurrences: ScheduleOccurrence[]; events: ScheduleEvent[]; schedulingAvailable: boolean; schedulingMessage: string; onClose: () => void; onChanged: () => void | Promise<void>; onDeleted: (scheduleId: string) => void; onViewOccurrence: (occurrence: ScheduleOccurrence) => void;
}) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  const [name, setName] = useState(schedule.name);
  const [recurrence, setRecurrence] = useState<RecurrenceDraft>(() => schedule.trigger_kind === "manual"
    ? { ...DEFAULT_RECURRENCE, kind: "manual" }
    : schedule.trigger_kind === "date"
    ? { ...DEFAULT_RECURRENCE, kind: "once", onceAt: toDateTimeLocal(schedule.run_at) }
    : cronToDraft(schedule.cron) ?? { ...DEFAULT_RECURRENCE, kind: "custom", customCron: schedule.cron });
  const initialTasks = useMemo(() => readScheduleTasks(schedule.arguments), [schedule.arguments]);
  const [tasks, setTasks] = useState<SelectedScheduleTask[]>(initialTasks);
  const [clientIds, setClientIds] = useState<string[]>(schedule.target.client_ids ?? []);
  const [segmentIds, setSegmentIds] = useState<string[]>(schedule.target.segment_ids ?? []);
  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [segments, setSegments] = useState<SegmentCatalogItem[]>([]);
  const [clientsLoading, setClientsLoading] = useState(true);
  const [clientsLoaded, setClientsLoaded] = useState(false);
  const [segmentsLoaded, setSegmentsLoaded] = useState(false);
  const [clientError, setClientError] = useState("");
  const [segmentError, setSegmentError] = useState("");
  const [reminderEnabled, setReminderEnabled] = useState(schedule.reminder_enabled);
  const [reminderMinutes, setReminderMinutes] = useState(schedule.reminder_minutes);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [overwritePolicy, setOverwritePolicy] = useState<"skip_existing" | "replace">(() => initialTasks[0]?.overwrite_policy ?? "skip_existing");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [monthlyDatesError, setMonthlyDatesError] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [step, setStep] = useState(1);
  const { pushNotification } = useAppStatus();
  const trigger = useMemo(() => { try { return recurrenceToTrigger(recurrence); } catch { return null; } }, [recurrence]);
  const deleteModalRef = useModalAccessibility<HTMLElement>({ onClose: () => setDeleteOpen(false), enabled: deleteOpen });
  const loadTargets = async () => {
    setClientsLoading(true);
    setClientsLoaded(false);
    setClientError("");
    setSegmentError("");
    setSegmentsLoaded(false);
    const [clientResult, segmentResult] = await Promise.allSettled([fetchClients(), fetchSegmentCatalog()]);
    if (clientResult.status === "fulfilled") {
      setClients(clientResult.value.clients);
      setClientsLoaded(true);
      if (schedule.target.kind === "client" && schedule.target.value && !schedule.target.client_ids?.length) {
        const legacyClient = clientResult.value.clients.find((client) => [client.clientId, client.username, client.gstin, client.displayName, client.name].includes(schedule.target.value ?? ""));
        if (legacyClient) setClientIds([legacyClient.clientId]);
        else setClientError("The saved client could not be found. Reload the target list before continuing.");
      }
    } else {
      setClientError("Clients could not be loaded.");
    }
    setClientsLoading(false);
    if (segmentResult.status === "fulfilled") {
      const loadedSegments = segmentResult.value;
      setSegments(loadedSegments);
      setSegmentsLoaded(true);
      if (schedule.target.kind === "segment" && schedule.target.value && !schedule.target.segment_ids?.length) {
        const legacySegment = loadedSegments.find((item) => item.displayName === schedule.target.value);
        if (legacySegment) setSegmentIds([legacySegment.segmentId]);
        else setSegmentError("The saved segment could not be found. Reload the target list before continuing.");
      }
    } else {
      setSegmentError("Segments could not be loaded.");
    }
  };
  useEffect(() => { void loadTargets(); }, [schedule.target.kind, schedule.target.value]);
  const legacyClientId = clients.find((client) => [client.clientId, client.username, client.gstin, client.displayName, client.name].includes(schedule.target.value ?? ""))?.clientId;
  const oldClients = schedule.target.client_ids ?? (schedule.target.kind === "client" && schedule.target.value ? [legacyClientId ?? schedule.target.value] : []);
  const oldSegments = schedule.target.segment_ids ?? (schedule.target.kind === "segment" && schedule.target.value
    ? segments.filter((item) => item.displayName === schedule.target.value).map((item) => item.segmentId)
    : []);
  const sameIds = (left: string[], right: string[]) => JSON.stringify([...left].sort()) === JSON.stringify([...right].sort());
  const tasksChanged = JSON.stringify(tasks) !== JSON.stringify(initialTasks);
  const triggerChanged = trigger && (trigger.triggerKind !== schedule.trigger_kind || trigger.cron !== schedule.cron.trim() || trigger.runAt !== schedule.run_at);
  const executionChanged = triggerChanged || !sameIds(clientIds, oldClients)
    || !sameIds(segmentIds, oldSegments) || tasksChanged;
  const targetsReady = clientsLoaded && clientIds.every((id) => clients.some((client) => client.clientId === id)) && (!segmentIds.length ? true : segmentsLoaded && segmentIds.every((id) => segments.some((segment) => segment.segmentId === id)));
  const steps = ["Task & clients", "Recurring trigger", "Notifications", "Review & authorize", "Recent occurrences"];
  const latestOccurrence = occurrences[0];
  const update = async () => {
    setBusy(true); setMessage("");
    try {
      const payload: Record<string, unknown> = {
        schedule_id: schedule.schedule_id, expected_revision: schedule.revision,
        reminder_enabled: reminderEnabled, reminder_minutes: reminderMinutes,
      };
      if (name.trim() !== schedule.name) payload.name = name.trim();
      if (trigger && triggerChanged) { payload.cron = trigger.cron; payload.trigger_kind = trigger.triggerKind; payload.run_at = trigger.runAt || null; payload.timezone = schedule.timezone; }
      if (!sameIds(clientIds, oldClients) || !sameIds(segmentIds, oldSegments)) payload.target = { kind: "selection", client_ids: clientIds, segment_ids: segmentIds };
      if (tasksChanged) payload.arguments = { tasks };
      const result = await runUiTool("update_schedule", payload, { approvalConfirmed: true });
      const updated = result.safe_summary.schedule as ScheduleRecord;
      if (executionChanged) {
        await runUiTool("authorize_schedule", {
          schedule_id: updated.schedule_id,
          expected_revision: updated.revision,
          dynamic_segment_membership: Boolean(updated.target.segment_ids?.length),
        }, { approvalConfirmed: true });
        await runUiTool("enable_schedule", { schedule_id: updated.schedule_id }, { approvalConfirmed: true });
      }
      await onChanged();
      await reportScheduleFeedback(pushNotification, { action: "updated", scheduleName: name.trim() || schedule.name, outcome: "success" });
      setBusy(false);
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : "Could not update schedule.";
      setMessage(errorMessage);
      await reportScheduleFeedback(pushNotification, { action: "updated", scheduleName: name.trim() || schedule.name, outcome: "error", errorMessage });
      setBusy(false);
    }
  };
  const runNow = async () => {
    setBusy(true); setMessage("");
    try {
      await runUiTool("run_schedule_now", { schedule_id: schedule.schedule_id }, { approvalConfirmed: true });
      await onChanged();
      await reportScheduleFeedback(pushNotification, { action: "manual_occurrence_prepared", scheduleName: schedule.name, outcome: "success" });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : "Could not prepare a manual occurrence.";
      setMessage(errorMessage);
      await reportScheduleFeedback(pushNotification, { action: "manual_occurrence_prepared", scheduleName: schedule.name, outcome: "error", errorMessage });
    } finally { setBusy(false); }
  };
  const deleteSchedule = async () => {
    setBusy(true); setMessage("");
    try {
      await runUiTool("delete_schedule", { schedule_id: schedule.schedule_id, expected_revision: schedule.revision }, { approvalConfirmed: true });
      await reportScheduleFeedback(pushNotification, { action: "deleted", scheduleName: schedule.name, outcome: "success" });
      setBusy(false);
      onDeleted(schedule.schedule_id);
      await onChanged();
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : "Could not delete schedule.";
      setDeleteOpen(false); setMessage(errorMessage);
      await reportScheduleFeedback(pushNotification, { action: "deleted", scheduleName: schedule.name, outcome: "error", errorMessage });
      setBusy(false);
    }
  };
  const dialogs = <><div className="schedule-modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}><section ref={modalRef} className="schedule-modal schedule-manage" role="dialog" aria-modal="true" aria-labelledby="manage-schedule-title" tabIndex={-1}>
    <header><div><span>Manage schedule · Step {step} of 5</span><h2 id="manage-schedule-title">{schedule.name}</h2></div><button className="icon-button" type="button" aria-label="Close manage schedule" onClick={onClose}><X size={18} /></button></header>
    <ol className="schedule-steps">{steps.map((label, index) => <li className={step === index + 1 ? "active" : step > index + 1 ? "done" : ""} key={label}><button type="button" className="schedule-step-button" aria-current={step === index + 1 ? "step" : undefined} onClick={() => setStep(index + 1)}><span>{step > index + 1 ? <Check size={13} /> : index + 1}</span>{label}</button></li>)}</ol>
    <div className="schedule-modal__body schedule-manage__body">
      {step === 1 ? <TaskAndClientsStep name={name} onNameChange={setName} tasks={tasks} onTasksChange={setTasks} advancedOpen={advancedOpen} onAdvancedChange={() => setAdvancedOpen((open) => !open)} overwritePolicy={overwritePolicy} onOverwritePolicyChange={(policy) => { setOverwritePolicy(policy); setTasks((current) => current.map((task) => ({ ...task, overwrite_policy: policy }))); }} clients={clients} clientsLoading={clientsLoading} clientError={clientError} segments={segments} segmentsLoaded={segmentsLoaded} segmentError={segmentError} clientIds={clientIds} segmentIds={segmentIds} onTargetsChange={(next) => { setClientIds(next.clientIds); setSegmentIds(next.segmentIds); }} onRetry={() => void loadTargets()} /> : null}
      {step === 2 ? <TriggerStep recurrence={recurrence} trigger={trigger} onChange={(patch) => setRecurrence((current) => ({ ...current, ...patch }))} onMonthlyDatesErrorChange={setMonthlyDatesError} /> : null}
      {step === 3 ? <NotificationsStep reminderEnabled={reminderEnabled} reminderMinutes={reminderMinutes} onReminderEnabledChange={setReminderEnabled} onReminderMinutesChange={setReminderMinutes} /> : null}
      {step === 4 ? <ReviewStep targetLabel={`${clientIds.length} direct client${clientIds.length === 1 ? "" : "s"} · ${segmentIds.length} segment${segmentIds.length === 1 ? "" : "s"}`} tasks={tasks} recurrenceLabel={trigger ? describeScheduleTrigger(trigger.triggerKind, trigger.cron, trigger.runAt) : "Invalid recurrence"} reminderEnabled={reminderEnabled} reminderMinutes={reminderMinutes} /> : null}
      {step === 5 ? <div className="schedule-history"><h3><CalendarClock size={17} /> Recent occurrences</h3>{latestOccurrence ? <button className="schedule-card__metric schedule-card__metric--interactive" type="button" aria-label={`View latest occurrence for ${schedule.name}`} onClick={() => onViewOccurrence(latestOccurrence)}><span>Latest occurrence</span><strong>{new Date(latestOccurrence.fire_time_utc).toLocaleString("en-IN")}</strong></button> : <p className="schedule-message">Not run yet.</p>}{events.filter((event) => event.event_type === "startup_recovery_failed").map((event) => <p className="schedule-message" key={event.event_id}>{new Date(event.due_at).toLocaleString("en-IN")}: {event.payload.reason}</p>)}</div> : null}
      {!schedulingAvailable ? <p className="schedule-error" role="alert">{schedulingMessage}</p> : null}
      {message ? <p className="schedule-error" role="alert">{message}</p> : null}
    </div>
    <footer><div className="schedule-manage__footer-actions">{step === 1 ? <button className="schedule-wizard__advanced-toggle" type="button" aria-expanded={advancedOpen} onClick={() => setAdvancedOpen((open) => !open)}>Advanced</button> : null}<button type="button" onClick={onClose}>Close</button><button className="schedule-danger" type="button" disabled={busy || !schedulingAvailable} onClick={() => setDeleteOpen(true)}><Trash2 size={15} /> Delete</button><button type="button" disabled={busy || !schedulingAvailable} title="Prepares a separate manual occurrence for final approval" onClick={() => void runNow()}><Play size={15} /> Run now</button></div><div className="schedule-manage__footer-actions">{step > 1 ? <button type="button" onClick={() => setStep(step - 1)}><ChevronLeft size={16} /> Back</button> : null}{step < 5 ? <button className="schedules-primary" type="button" onClick={() => setStep(step + 1)}>Continue <ChevronRight size={16} /></button> : null}<button className="schedules-primary" type="button" disabled={!schedulingAvailable || busy || !tasks.length || Boolean(monthlyDatesError) || !trigger || !targetsReady || !name.trim() || (!clientIds.length && !segmentIds.length)} onClick={() => void update()}>{busy ? "Saving..." : executionChanged ? "Review & enable" : "Save changes"}</button></div></footer>
  </section></div>{deleteOpen ? <div className="schedule-modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && setDeleteOpen(false)}><section ref={deleteModalRef} className="schedule-modal schedule-confirm" role="dialog" aria-modal="true" aria-labelledby="delete-schedule-title" tabIndex={-1}><header><div><span>Permanent action</span><h2 id="delete-schedule-title">Delete schedule?</h2></div></header><div className="schedule-modal__body schedule-confirm__body"><p><strong>{schedule.name}</strong> and its schedule-only history will be deleted. Completed Task history will remain.</p><p>This cannot be undone.</p></div><footer><button type="button" disabled={busy} onClick={() => setDeleteOpen(false)}>Cancel</button><button className="schedule-danger" type="button" disabled={busy} onClick={() => void deleteSchedule()}>{busy ? "Deleting..." : "Delete schedule"}</button></footer></section></div> : null}</>;
  return createPortal(dialogs, document.body);
}

function toDateTimeLocal(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(date);
  const get = (kind: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === kind)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`;
}

function readScheduleTasks(argumentsValue: Record<string, unknown>): SelectedScheduleTask[] {
  const rawTasks = argumentsValue.tasks;
  if (!Array.isArray(rawTasks)) return [];
  return rawTasks.flatMap((rawTask) => {
    if (!rawTask || typeof rawTask !== "object") return [];
    const task = rawTask as Record<string, unknown>;
    if (typeof task.key !== "string" || !task.key) return [];
    const rawPeriod = task.period;
    const period = rawPeriod && typeof rawPeriod === "object" ? rawPeriod as Record<string, unknown> : null;
    const policy = period?.policy;
    const periods = Array.isArray(period?.periods) ? period.periods.filter((item): item is string => typeof item === "string") : [];
    const validPolicy = policy === "previous_month" || policy === "current_month" || policy === "explicit" || policy === "from_month_to_run_date";
    return [{
      key: task.key,
      period: validPolicy ? { policy, periods } : undefined,
      overwrite_policy: task.overwrite_policy === "replace" ? "replace" : "skip_existing",
    }];
  });
}
