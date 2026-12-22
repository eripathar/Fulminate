import { CalendarDays } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ClientTargetSelector, type ClientTargetSelection } from "../clients/components/ClientTargetSelector";
import type { ClientRecord, SegmentCatalogItem } from "../clients/records";
import { describeScheduleTrigger, HOURLY_INTERVALS, parseMonthlyDates, recurrenceToTrigger, type RecurrenceDraft, type RecurrenceKind } from "./scheduleRecurrence";
import { ScheduleTaskSelector, type SelectedScheduleTask } from "./ScheduleTaskSelector";

const TRIGGER_KINDS: RecurrenceKind[] = ["manual", "once", "hourly", "daily", "weekly", "monthly", "yearly", "custom"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export function TaskAndClientsStep({ name, onNameChange, tasks, onTasksChange, advancedOpen, onAdvancedChange, overwritePolicy, onOverwritePolicyChange, clients, clientsLoading, clientError, segments, segmentsLoaded, segmentError, clientIds, segmentIds, onTargetsChange, onRetry, targetNotice = "", targetsLocked = false }: {
  name: string; onNameChange: (value: string) => void; tasks: SelectedScheduleTask[]; onTasksChange: (value: SelectedScheduleTask[]) => void; advancedOpen: boolean; onAdvancedChange: () => void; overwritePolicy: "skip_existing" | "replace"; onOverwritePolicyChange: (value: "skip_existing" | "replace") => void; clients: ClientRecord[]; clientsLoading: boolean; clientError: string; segments: SegmentCatalogItem[]; segmentsLoaded: boolean; segmentError: string; clientIds: string[]; segmentIds: string[]; onTargetsChange: (value: ClientTargetSelection) => void; onRetry: () => void; targetNotice?: string; targetsLocked?: boolean;
}) {
  return <div className="schedule-form-section"><label>Schedule name<input value={name} maxLength={120} onChange={(event) => onNameChange(event.target.value)} /></label><ScheduleTaskSelector value={tasks} onChange={onTasksChange} overwritePolicy={overwritePolicy} />{advancedOpen ? <div className="schedule-advanced"><label>Existing files<select value={overwritePolicy} onChange={(event) => onOverwritePolicyChange(event.target.value as "skip_existing" | "replace")}><option value="skip_existing">Skip valid existing files</option><option value="replace">Download again and replace existing files</option></select></label></div> : null}<div className="schedule-target-area">{targetNotice ? <p className="schedule-target-notice" role="status">{targetNotice}</p> : null}<ClientTargetSelector clients={clients} clientsLoading={clientsLoading} clientError={clientError} segments={segments} segmentsLoaded={segmentsLoaded} segmentError={segmentError} selection={{ clientIds, segmentIds }} disabled={targetsLocked} onChange={onTargetsChange} onRetry={onRetry} /></div></div>;
}

export function NotificationsStep({ reminderEnabled, reminderMinutes, onReminderEnabledChange, onReminderMinutesChange }: { reminderEnabled: boolean; reminderMinutes: number; onReminderEnabledChange: (enabled: boolean) => void; onReminderMinutesChange: (minutes: number) => void }) {
  return <div className="schedule-form-section"><label className="schedule-toggle"><span>Enable Notifications</span><input type="checkbox" checked={reminderEnabled} onChange={(event) => onReminderEnabledChange(event.target.checked)} /></label><label>Remind me before<span className="schedule-number-field"><input type="number" min="5" max="60" step="5" inputMode="numeric" aria-label="Reminder lead time in minutes" disabled={!reminderEnabled} value={reminderMinutes} onChange={(event) => onReminderMinutesChange(Number(event.target.value))} /><span>minutes</span></span></label><p className="schedule-privacy">Native notifications use the task name only.</p></div>;
}

export function ReviewStep({ targetLabel, tasks, recurrenceLabel, reminderEnabled, reminderMinutes }: { targetLabel: string; tasks: SelectedScheduleTask[]; recurrenceLabel: string; reminderEnabled: boolean; reminderMinutes: number }) {
  return <div className="schedule-review"><ReviewRow label="Tasks" value={tasks.map(describeTask).join(", ") || "No tasks selected"} /><ReviewRow label="Target" value={targetLabel} /><ReviewRow label="Recurrence" value={recurrenceLabel} /><ReviewRow label="Timezone" value="Asia/Kolkata" /><ReviewRow label="Reminder" value={reminderEnabled ? `${reminderMinutes} minutes before` : "Off"} /><div className="schedule-authorization"><strong>Future routine runs authorized</strong><p>This authorization covers selected tasks, clients, period rules, recurrence, and existing-file policy. Execution changes require a new review.</p></div></div>;
}

export function TriggerStep({ recurrence, trigger, onChange, onMonthlyDatesErrorChange = () => undefined }: { recurrence: RecurrenceDraft; trigger: ReturnType<typeof recurrenceToTrigger> | null; onChange: (patch: Partial<RecurrenceDraft>) => void; onMonthlyDatesErrorChange?: (error: string) => void }) {
  useEffect(() => { if (recurrence.kind !== "monthly") onMonthlyDatesErrorChange(""); }, [recurrence.kind, onMonthlyDatesErrorChange]);
  return <div className="schedule-form-section"><div className="schedule-choice-grid">{TRIGGER_KINDS.map((kind) => <button className={recurrence.kind === kind ? "active" : ""} type="button" key={kind} onClick={() => onChange({ kind })}>{kind}</button>)}</div>
    {recurrence.kind === "once" ? <label>Run once at (Asia/Kolkata)<input type="datetime-local" value={recurrence.onceAt} onChange={(event) => onChange({ onceAt: event.target.value })} /></label> : null}
    {recurrence.kind === "hourly" ? <label>Clock-aligned interval<select value={recurrence.hourlyInterval} onChange={(event) => onChange({ hourlyInterval: Number(event.target.value) })}>{HOURLY_INTERVALS.map((hours) => <option key={hours} value={hours}>Every {hours} hour{hours === 1 ? "" : "s"}</option>)}</select><small>Runs on clock boundaries, not relative to creation time.</small></label> : null}
    {recurrence.kind === "manual" ? <small>Runs only when you click Run now.</small> : null}
    {!["manual", "once", "hourly", "custom"].includes(recurrence.kind) ? <label>Run at<input type="time" value={recurrence.time} onChange={(event) => onChange({ time: event.target.value })} /></label> : null}
    {recurrence.kind === "weekly" ? <fieldset><legend>Weekdays</legend><div className="schedule-day-grid">{["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((label, day) => <button className={recurrence.weekdays.includes(day) ? "active" : ""} type="button" key={label} onClick={() => onChange({ weekdays: recurrence.weekdays.includes(day) ? recurrence.weekdays.filter((item) => item !== day) : [...recurrence.weekdays, day] })}>{label}</button>)}</div></fieldset> : null}
    {recurrence.kind === "monthly" ? <MonthlyDatesField monthDays={recurrence.monthDays} onChange={(monthDays) => onChange({ monthDays })} onValidityChange={onMonthlyDatesErrorChange} /> : null}
    {recurrence.kind === "yearly" ? <div className="schedule-yearly-fields"><label>Month<select value={recurrence.yearMonth} onChange={(event) => onChange({ yearMonth: Number(event.target.value) })}>{MONTHS.map((month, index) => <option key={month} value={index + 1}>{month}</option>)}</select></label><label>Day<input type="number" min="1" max="31" value={recurrence.yearDay} onChange={(event) => onChange({ yearDay: Math.min(31, Math.max(1, Number(event.target.value) || 1)) })} /></label></div> : null}
    {recurrence.kind === "custom" ? <label>Custom cron<input aria-label="Custom cron expression" placeholder="e.g. 0 */2 * * *" value={recurrence.customCron} onChange={(event) => onChange({ customCron: event.target.value })} /><small>Five fields. Use named weekdays (mon–sun); runs must be at least 15 minutes apart.</small></label> : null}
    <div className="schedule-summary"><CalendarDays size={18} /><div><span>Schedule meaning</span><strong>{trigger ? describeScheduleTrigger(trigger.triggerKind, trigger.cron, trigger.runAt) : "Choose a valid recurrence"}</strong><small>{trigger?.triggerKind === "manual" ? "No automatic trigger" : `Asia/Kolkata · ${trigger?.triggerKind === "date" ? "one-time trigger" : `backend cron: ${trigger?.cron || "—"}`}`}</small></div></div>
    {recurrence.kind !== "manual" ? <div className="schedule-summary">Keep Fulminate running. Missed-run catch-up is a work in progress.</div> : null}
  </div>;
}

function MonthlyDatesField({ monthDays, onChange, onValidityChange }: { monthDays: number[]; onChange: (monthDays: number[]) => void; onValidityChange: (error: string) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const normalizedDays = monthDays.join(", ");
  const [value, setValue] = useState(normalizedDays);
  const [error, setError] = useState("");
  const previousDays = useRef(normalizedDays);
  useEffect(() => {
    if (previousDays.current === normalizedDays) return;
    previousDays.current = normalizedDays;
    if (document.activeElement !== inputRef.current) setValue(normalizedDays);
  }, [normalizedDays]);
  const validate = (nextValue: string, normalize = false) => {
    const result = parseMonthlyDates(nextValue);
    setError(result.error);
    onValidityChange(result.error);
    if (!result.error) {
      onChange(result.monthDays);
      if (normalize) setValue(result.monthDays.join(", "));
    }
  };
  return <label>Dates<input ref={inputRef} aria-label="Monthly dates" aria-invalid={Boolean(error)} placeholder="e.g. 14, 20, 28" value={value} onChange={(event) => { setValue(event.target.value); validate(event.target.value); }} onBlur={() => validate(value, true)} /><small>Separate dates with commas or spaces. Dates 29–31 are skipped in shorter months.</small>{error ? <small className="schedule-inline-error" role="alert">{error}</small> : null}</label>;
}

function ReviewRow({ label, value }: { label: string; value: string }) { return <div className="schedule-review__row"><span>{label}</span><strong>{value}</strong></div>; }

function describeTask(task: SelectedScheduleTask): string {
  return task.key.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
