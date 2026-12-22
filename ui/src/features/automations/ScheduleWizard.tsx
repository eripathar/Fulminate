import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronLeft, ChevronRight, X } from "lucide-react";
import { fetchClients, fetchSegmentCatalog } from "../clients/api";
import type { ClientRecord, SelectedClient, SegmentCatalogItem } from "../clients/records";
import { formatSelectedNames } from "../clients/components/ClientTargetSelector";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { listSchedules, runUiTool, type ScheduleRecord } from "./api";
import { DEFAULT_RECURRENCE, describeScheduleTrigger, recurrenceToTrigger, type RecurrenceDraft } from "./scheduleRecurrence";
import { readSchedulePreferences } from "./schedulePreferences";
import { useAppStatus } from "../../app/status/AppStatusContext";
import { reportScheduleFeedback } from "./scheduleFeedback";
import { NotificationsStep, TaskAndClientsStep, TriggerStep } from "./ScheduleWizardSteps";
import type { SelectedScheduleTask } from "./ScheduleTaskSelector";
export function ScheduleWizard({ selectedClient, initialStep = 1, onClose, onCreated }: {
  selectedClient?: SelectedClient; initialStep?: number; onClose: () => void; onCreated: () => void | Promise<void>;
}) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  const preferences = useMemo(readSchedulePreferences, []);
  const [step, setStep] = useState(Math.min(4, Math.max(1, initialStep)));
  const [name, setName] = useState("GST Schedule");
  const [tasks, setTasks] = useState<SelectedScheduleTask[]>([{ key: "gstr2b_json", period: { policy: "previous_month", periods: [] }, overwrite_policy: "skip_existing" }]);
  const [clientIds, setClientIds] = useState<string[]>(() => selectedClient ? [selectedClient.clientId] : []);
  const [segmentIds, setSegmentIds] = useState<string[]>([]);
  const [clients, setClients] = useState<ClientRecord[]>(() => selectedClient ? [selectedClient] : []);
  const [segments, setSegments] = useState<SegmentCatalogItem[]>([]);
  const [clientsLoading, setClientsLoading] = useState(true);
  const [clientsLoaded, setClientsLoaded] = useState(false);
  const [segmentsLoaded, setSegmentsLoaded] = useState(false);
  const [clientError, setClientError] = useState("");
  const [segmentError, setSegmentError] = useState("");
  const [recurrence, setRecurrence] = useState<RecurrenceDraft>(DEFAULT_RECURRENCE);
  const [reminderEnabled, setReminderEnabled] = useState(preferences.remindersEnabled);
  const [reminderMinutes, setReminderMinutes] = useState(preferences.reminderMinutes);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [overwritePolicy, setOverwritePolicy] = useState<"skip_existing" | "replace">("skip_existing");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [nameError, setNameError] = useState("");
  const [targetError, setTargetError] = useState("");
  const [recurrenceError, setRecurrenceError] = useState("");
  const [monthlyDatesError, setMonthlyDatesError] = useState("");
  const [notificationError, setNotificationError] = useState("");
  const [created, setCreated] = useState<ScheduleRecord | null>(null);
  const createAttempt = useRef<{ payload: string; requestId: string } | null>(null);
  const { pushNotification } = useAppStatus();
  const trigger = useMemo(() => { try { return recurrenceToTrigger(recurrence); } catch { return null; } }, [recurrence]);
  const targetLabel = `${clientIds.length} direct client${clientIds.length === 1 ? "" : "s"} · ${segmentIds.length} segment${segmentIds.length === 1 ? "" : "s"}`;
  const selectedClientNames = clientIds.map((id) => clients.find((client) => client.clientId === id)?.displayName ?? "Unavailable client");
  const selectedSegmentNames = segmentIds.map((id) => segments.find((segment) => segment.segmentId === id)?.displayName ?? "Unavailable segment");
  const selectedClientFallback = Boolean(selectedClient && clientIds.length === 1 && clientIds[0] === selectedClient.clientId && !segmentIds.length && !clientsLoaded);
  const clientTargetsReady = (clientsLoaded && clientIds.every((id) => clients.some((client) => client.clientId === id))) || selectedClientFallback;
  const targetsReady = clientTargetsReady && (!segmentIds.length || (segmentsLoaded && segmentIds.every((id) => segments.some((segment) => segment.segmentId === id))));
  const updateRecurrence = (patch: Partial<RecurrenceDraft>) => {
    if (patch.kind && patch.kind !== "monthly") setMonthlyDatesError("");
    setRecurrence((current) => ({ ...current, ...patch }));
  };
  const validateStep = (stepToValidate: number): boolean => {
    if (stepToValidate === 1) {
      const nextNameError = name.trim() ? "" : "Enter a schedule name.";
      const nextTargetError = !tasks.length ? "Select at least one GST task."
        : !targetsReady
        ? clientsLoading || !clientsLoaded ? "Wait for clients to finish loading." : "Reload the target lists before continuing."
        : (!clientIds.length && !segmentIds.length) ? "Choose at least one client or segment." : "";
      setNameError(nextNameError); setTargetError(nextTargetError);
      return !nextNameError && !nextTargetError;
    }
    if (stepToValidate === 2) {
      let nextRecurrenceError = monthlyDatesError;
      if (!nextRecurrenceError) {
        try { recurrenceToTrigger(recurrence); } catch (reason) { nextRecurrenceError = reason instanceof Error ? reason.message : "Choose a valid recurrence."; }
      }
      setRecurrenceError(nextRecurrenceError);
      return !nextRecurrenceError;
    }
    if (stepToValidate === 3) {
      const nextNotificationError = reminderEnabled && ![5, 10, 15, 30, 60].includes(reminderMinutes) ? "Choose a valid reminder interval." : "";
      setNotificationError(nextNotificationError);
      return !nextNotificationError;
    }
    return validateStep(1) && validateStep(2) && validateStep(3);
  };
  const goToStep = (requestedStep: number) => {
    if (requestedStep <= step) { setStep(requestedStep); return; }
    for (let stepToValidate = step; stepToValidate < requestedStep; stepToValidate += 1) {
      if (!validateStep(stepToValidate)) { setStep(stepToValidate); return; }
    }
    setStep(requestedStep);
  };
  const loadTargets = async () => {
    setClientsLoading(true);
    setClientsLoaded(false);
    setClientError("");
    setSegmentError("");
    setSegmentsLoaded(false);
    const [clientResult, segmentResult] = await Promise.allSettled([fetchClients(), fetchSegmentCatalog()]);
    if (clientResult.status === "fulfilled") {
      const loadedClients = selectedClient && !clientResult.value.clients.some((client) => client.clientId === selectedClient.clientId)
        ? [selectedClient, ...clientResult.value.clients]
        : clientResult.value.clients;
      setClients(loadedClients);
      setClientsLoaded(true);
    } else {
      setClientError("Clients could not be loaded.");
    }
    setClientsLoading(false);
    if (segmentResult.status === "fulfilled") {
      setSegments(segmentResult.value);
      setSegmentsLoaded(true);
    } else {
      setSegmentError("Segments could not be loaded.");
    }
  };
  useEffect(() => { void loadTargets(); }, []);
  const authorize = async (schedule: ScheduleRecord) => {
    await runUiTool("authorize_schedule", { schedule_id: schedule.schedule_id, expected_revision: schedule.revision, dynamic_segment_membership: Boolean(schedule.target.segment_ids?.length) }, { approvalConfirmed: true });
    await runUiTool("enable_schedule", { schedule_id: schedule.schedule_id }, { approvalConfirmed: true });
  };
  const retryAuthorization = async () => {
    if (!created) return;
    setBusy(true); setError("");
    try {
      await authorize(created); await onCreated();
      await reportScheduleFeedback(pushNotification, { action: "created_and_enabled", scheduleName: created.name, outcome: "success" });
    } catch (reason) {
      const errorMessage = `The schedule exists but remains disabled. ${reason instanceof Error ? reason.message : "Authorization failed."}`;
      setError(errorMessage);
      await reportScheduleFeedback(pushNotification, { action: "created_and_enabled", scheduleName: created.name, outcome: "error", errorMessage });
      setBusy(false);
    }
  };
  const create = async () => {
    if (!validateStep(4) || !trigger) {
      const firstInvalidStep = [1, 2, 3].find((candidate) => !validateStep(candidate));
      setStep(firstInvalidStep ?? 1);
      return;
    }
    setBusy(true); setError("");
    const input = {
      name: name.trim(), tool_name: "task_scheduled_tasks",
      target: { kind: "selection", client_ids: clientIds, segment_ids: segmentIds },
      period: { policy: "previous_month", periods: [] },
      arguments: { tasks },
      cron: trigger.cron, trigger_kind: trigger.triggerKind, run_at: trigger.runAt || null,
      timezone: "Asia/Kolkata", misfire_policy: "run_once",
      reminder_enabled: reminderEnabled, reminder_minutes: reminderMinutes,
    };
    const serialized = JSON.stringify(input);
    if (createAttempt.current?.payload !== serialized) createAttempt.current = { payload: serialized, requestId: crypto.randomUUID() };
    try {
      const result = await runUiTool("create_schedule", input, { approvalConfirmed: true, sourceRequestId: createAttempt.current.requestId });
      const schedule = result.safe_summary.schedule as ScheduleRecord;
      setCreated(schedule); await authorize(schedule); await onCreated();
      await reportScheduleFeedback(pushNotification, { action: "created_and_enabled", scheduleName: schedule.name, outcome: "success" });
    } catch (reason) {
      const candidates = (await listSchedules().catch(() => [])).filter((item) => item.name === input.name && item.cron === input.cron && item.run_at === (input.run_at ?? ""));
      const errorMessage = `${reason instanceof Error ? reason.message : "Creation response was not received."}${candidates.length ? " The saved result was found; review it before retrying." : " Retry will safely reconcile this same request."}`;
      setError(errorMessage);
      await reportScheduleFeedback(pushNotification, { action: "created_and_enabled", scheduleName: input.name, outcome: "error", errorMessage });
      setBusy(false);
    }
  };
  const steps = ["Task & clients", "Recurring trigger", "Notifications", "Review & authorize"];

  const dialog = <div className="schedule-modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}><section ref={modalRef} className="schedule-modal schedule-wizard" role="dialog" aria-modal="true" aria-label="Schedule wizard" tabIndex={-1}>
    <header><div><span>New schedule · Step {step} of 4</span></div><button className="icon-button" type="button" aria-label="Close schedule wizard" onClick={onClose}><X size={18} /></button></header>
    <ol className="schedule-steps">{steps.map((label, index) => <li className={step === index + 1 ? "active" : step > index + 1 ? "done" : ""} key={label}><button type="button" className="schedule-step-button" aria-current={step === index + 1 ? "step" : undefined} onClick={() => goToStep(index + 1)}><span>{step > index + 1 ? <Check size={13} /> : index + 1}</span>{label}</button></li>)}</ol>
    <div className="schedule-modal__body">
      {step === 1 ? <TaskAndClientsStep name={name} onNameChange={setName} tasks={tasks} onTasksChange={setTasks} advancedOpen={advancedOpen} onAdvancedChange={() => setAdvancedOpen((open) => !open)} overwritePolicy={overwritePolicy} onOverwritePolicyChange={(policy) => { setOverwritePolicy(policy); setTasks((current) => current.map((task) => ({ ...task, overwrite_policy: policy }))); }} clients={clients} clientsLoading={clientsLoading} clientError={clientError} segments={segments} segmentsLoaded={segmentsLoaded} segmentError={segmentError} clientIds={clientIds} segmentIds={segmentIds} targetNotice={selectedClient ? "" : "No workspace client selected — choose one or more clients or segments for this schedule."} targetsLocked={Boolean(selectedClient && !clientsLoaded)} onTargetsChange={(next) => { setClientIds(next.clientIds); setSegmentIds(next.segmentIds); }} onRetry={() => void loadTargets()} /> : null}
      {step === 2 ? <TriggerStep recurrence={recurrence} trigger={trigger} onChange={updateRecurrence} onMonthlyDatesErrorChange={setMonthlyDatesError} /> : null}
      {step === 3 ? <NotificationsStep reminderEnabled={reminderEnabled} reminderMinutes={reminderMinutes} onReminderEnabledChange={setReminderEnabled} onReminderMinutesChange={setReminderMinutes} /> : null}
      {step === 4 ? <div className="schedule-review"><ReviewRow label="Tasks" value={tasks.map(describeTask).join(", ")} /><ReviewRow label="Target" value={targetLabel} /><ReviewRow label="Recurrence" value={trigger ? describeScheduleTrigger(trigger.triggerKind, trigger.cron, trigger.runAt) : "Invalid recurrence"} /><ReviewRow label="Timezone" value="Asia/Kolkata" /><ReviewRow label="Reminder" value={reminderEnabled ? `${reminderMinutes} minutes before · informational only` : "Off"} /><div className="schedule-authorization"><strong>Future routine runs authorized</strong><p>This authorization covers selected tasks, clients, period rules, recurrence, and existing-file policy. Execution changes require a new review.</p></div></div> : null}
      {step === 1 && nameError ? <p className="schedule-inline-error" role="alert">{nameError}</p> : null}
      {step === 1 && targetError ? <p className="schedule-inline-error" role="alert">{targetError}</p> : null}
      {step === 2 && recurrenceError ? <p className="schedule-inline-error" role="alert">{recurrenceError}</p> : null}
      {step === 3 && notificationError ? <p className="schedule-inline-error" role="alert">{notificationError}</p> : null}
      {step === 4 && segmentIds.length ? <p className="schedule-message">Selected segments use their current membership when each scheduled run starts.</p> : null}
      {error ? <div className="schedule-error" role="alert">{error}{created ? <button type="button" disabled={busy} onClick={() => void retryAuthorization()}>Retry authorization</button> : null}</div> : null}
    </div>
    <footer><div className="schedule-wizard__footer-start">{step === 1 ? <button className="schedule-wizard__advanced-toggle" type="button" aria-expanded={advancedOpen} onClick={() => setAdvancedOpen((open) => !open)}>Advanced</button> : null}</div><div className="schedule-wizard__footer-actions"><button type="button" onClick={step === 1 ? onClose : () => setStep(step - 1)}>{step === 1 ? null : <ChevronLeft size={16} />} {step === 1 ? "Cancel" : "Back"}</button>{step < 4 ? <button className="schedules-primary" type="button" onClick={() => goToStep(step + 1)}>Continue <ChevronRight size={16} /></button> : <button className="schedules-primary" type="button" disabled={busy} onClick={() => void create()}>{busy ? "Creating..." : "Create, authorize & enable"}</button>}</div></footer>
  </section></div>;
  return createPortal(dialog, document.body);
}

function ReviewRow({ label, value }: { label: string; value: string }) { return <div className="schedule-review__row"><span>{label}</span><strong>{value}</strong></div>; }

function describeTask(task: SelectedScheduleTask): string {
  const label = task.key.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
  if (task.period?.policy !== "from_month_to_run_date" || !task.period.periods[0]) return label;
  const period = task.period.periods[0];
  const month = new Date(`${period.slice(2)}-${period.slice(0, 2)}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "2-digit" }).replace(" ", " '");
  return `${label} · ${month} through run date`;
}
