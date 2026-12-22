import { Boxes, CalendarDays, ChevronDown } from "lucide-react";
import { type KeyboardEvent, useEffect, useId, useMemo, useRef, useState } from "react";
import { useModuleRegistry } from "../../app/modules/useModuleRegistry";

export type ScheduleTaskPeriod = { policy: "previous_month" | "current_month" | "explicit" | "from_month_to_run_date"; periods: string[] };
export type SelectedScheduleTask = { key: string; period?: ScheduleTaskPeriod; overwrite_policy: "skip_existing" | "replace" };
type Task = { key: string; label: string; kind: "return" | "proceeding"; api?: boolean };
type TaskFamily = { key: string; label: string; tasks: Task[]; period: boolean };

const RETURNS: Task[] = [
  { key: "gstr1_zip", label: "Zip", kind: "return" }, { key: "gstr1_pdf", label: "Pdf", kind: "return" },
  { key: "gstr2b_json", label: "Json", kind: "return" }, { key: "gstr2b_excel", label: "Xlsx", kind: "return" },
  { key: "gstr2a_json", label: "Json", kind: "return", api: true }, { key: "gstr3b_json", label: "Json", kind: "return", api: true },
  { key: "gstr3b_pdf", label: "Pdf", kind: "return" }, { key: "gstr3b_sysgen_pdf", label: "Pdf", kind: "return" },
];
const PROCEEDINGS: Task[] = [
  { key: "fetch_notices", label: "Sync", kind: "proceeding" }, { key: "fetch_appeals", label: "Sync", kind: "proceeding" }, { key: "fetch_drc03s", label: "Sync", kind: "proceeding" },
];
const FAMILIES: TaskFamily[] = [
  { key: "gstr1", label: "GSTR1", tasks: RETURNS.filter((task) => task.key.startsWith("gstr1_")), period: true },
  { key: "gstr2b", label: "GSTR 2B", tasks: RETURNS.filter((task) => task.key.startsWith("gstr2b_")), period: true },
  { key: "gstr3b", label: "GSTR 3B", tasks: RETURNS.filter((task) => task.key === "gstr3b_json" || task.key === "gstr3b_pdf"), period: true },
  { key: "gstr3b_sysgen", label: "GSTR 3B Sysgen", tasks: RETURNS.filter((task) => task.key === "gstr3b_sysgen_pdf"), period: true },
  { key: "notices", label: "Notices", tasks: PROCEEDINGS.filter((task) => task.key === "fetch_notices"), period: false },
  { key: "appeals", label: "Appeals", tasks: PROCEEDINGS.filter((task) => task.key === "fetch_appeals"), period: true },
  { key: "drc03", label: "DRC-03s", tasks: PROCEEDINGS.filter((task) => task.key === "fetch_drc03s"), period: true },
];
const defaultReturnPeriod: ScheduleTaskPeriod = { policy: "previous_month", periods: [] };

export function ScheduleTaskSelector({ value, onChange, overwritePolicy }: { value: SelectedScheduleTask[]; onChange: (value: SelectedScheduleTask[]) => void; overwritePolicy: SelectedScheduleTask["overwrite_policy"] }) {
  const { hasModule } = useModuleRegistry();
  const [familyPeriods, setFamilyPeriods] = useState<Record<string, ScheduleTaskPeriod>>({});
  const selected = useMemo(() => new Map(value.map((item) => [item.key, item])), [value]);
  const available = (task: Task) => task.kind === "return"
    ? hasModule("download-pw") && (!task.api || hasModule("download-api"))
    : hasModule("notices-basic");
  const toggle = (task: Task, period: ScheduleTaskPeriod) => onChange(selected.has(task.key)
    ? value.filter((item) => item.key !== task.key)
    : [...value, { key: task.key, period: task.kind === "proceeding" && task.key === "fetch_notices" ? undefined : { ...period }, overwrite_policy: overwritePolicy }]);
  const updatePeriod = (familyKey: string, keys: string[], period: ScheduleTaskPeriod) => {
    setFamilyPeriods((current) => ({ ...current, [familyKey]: period }));
    onChange(value.map((item) => keys.includes(item.key) ? { ...item, period } : item));
  };

  return <div className="schedule-task-selector">
    <div className="schedule-task-matrix" role="group" aria-label="GST tasks">
      {FAMILIES.map((family) => {
        const tasks = family.tasks.filter(available);
        if (!tasks.length) return null;
        return <TaskFamilyRow key={family.key} family={{ ...family, tasks }} selected={selected} draftPeriod={familyPeriods[family.key]} onToggle={toggle} onPeriod={updatePeriod} onBulk={() => undefined} />;
      })}
    </div>
  </div>;
}

function TaskFamilyRow({ family, selected, draftPeriod, onToggle, onPeriod, onBulk }: { family: TaskFamily; selected: Map<string, SelectedScheduleTask>; draftPeriod?: ScheduleTaskPeriod; onToggle: (task: Task, period: ScheduleTaskPeriod) => void; onPeriod: (familyKey: string, keys: string[], period: ScheduleTaskPeriod) => void; onBulk: () => void }) {
  const selectedTask = family.tasks.find((task) => selected.has(task.key));
  const selectedItem = selectedTask ? selected.get(selectedTask.key) : undefined;
  const isProceeding = family.tasks.some((task) => task.kind === "proceeding");
  const period = selectedItem?.period ?? draftPeriod ?? (isProceeding ? defaultProceedingPeriod() : defaultReturnPeriod);
  const periodKeys = family.tasks.map((task) => task.key);
  return <div className="schedule-task-matrix__row">
    <div className="schedule-task-matrix__name"><span aria-hidden="true" /> <strong title={family.label}>{family.label}</strong></div>
    <div className="schedule-task-matrix__formats" role="group" aria-label={`${family.label} formats`}>
      {family.tasks.map((task) => <button type="button" className={`schedule-format-chip${selected.has(task.key) ? " active" : ""}`} aria-pressed={selected.has(task.key)} key={task.key} onClick={() => onToggle(task, period)}>{task.label}</button>)}
    </div>
    {family.period ? isProceeding
      ? <ProceedingPeriodEditor value={period} onChange={(next) => onPeriod(family.key, periodKeys, next)} />
      : <ReturnPeriodEditor value={period} onChange={(next) => onPeriod(family.key, periodKeys, next)} />
      : <span className="schedule-task-matrix__period-placeholder" aria-hidden="true" />}
    {family.tasks.some((task) => task.kind === "return") ? <button type="button" className="schedule-task-row__bulk" aria-label={`Bulk ${family.label} downloads`} title="Bulk downloads coming soon" onClick={onBulk}><Boxes size={18} /></button> : <span className="schedule-task-matrix__bulk-placeholder" aria-hidden="true" />}
  </div>;
}

function ReturnPeriodEditor({ value, onChange }: { value: ScheduleTaskPeriod; onChange: (value: ScheduleTaskPeriod) => void }) {
  const [open, setOpen] = useState(false);
  const radioName = useId();
  const editorId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const editorRef = useRef<HTMLSpanElement>(null);
  const monthButtonRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const monthValue = periodMonthValue(value);
  const fixed = value.policy === "explicit";
  const label = fixed ? monthLabel(monthValue) : "Prev month";
  const returnFocusToTrigger = () => window.requestAnimationFrame(() => triggerRef.current?.focus());
  const close = (returnFocus = false) => {
    setOpen(false);
    if (returnFocus) returnFocusToTrigger();
  };
  const updateMonth = (month: string) => {
    onChange({ policy: "explicit", periods: [monthPeriod(month)] });
    close(true);
  };
  const openPicker = () => {
    const input = inputRef.current;
    if (!input) return;
    try { input.showPicker(); } catch { input.focus(); input.click(); }
  };
  useEffect(() => {
    if (!open) return;
    const closeOnOutsidePointerDown = (event: PointerEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (!editorRef.current?.contains(target) && !triggerRef.current?.contains(target)) close();
    };
    document.addEventListener("pointerdown", closeOnOutsidePointerDown);
    return () => document.removeEventListener("pointerdown", closeOnOutsidePointerDown);
  }, [open]);
  const handleEditorKeyDown = (event: KeyboardEvent<HTMLSpanElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
      return;
    }
    if (event.key !== "Tab") return;
    const editor = editorRef.current;
    if (!editor) return;
    const focusable = Array.from(editor.querySelectorAll<HTMLElement>('input[type="radio"]:not(:disabled), button:not(:disabled)'));
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (!first || !last) return;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };
  const handleTriggerKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (!open || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    close(true);
  };
  return <span className="schedule-task-period schedule-task-period--return">
    <button ref={triggerRef} type="button" aria-controls={editorId} aria-expanded={open} aria-haspopup="dialog" aria-label={`Select period, currently ${fixed ? label : "Previous month"}`} onClick={() => setOpen((current) => !current)} onKeyDown={handleTriggerKeyDown}><span>{label}</span><ChevronDown size={15} aria-hidden="true" /></button>
    {open ? <span ref={editorRef} id={editorId} className="schedule-task-period__editor" role="dialog" aria-label="Period" onKeyDown={handleEditorKeyDown}>
      <strong>Period</strong>
      <label><input type="radio" name={radioName} checked={!fixed} onChange={() => { onChange({ ...defaultReturnPeriod }); close(true); }} /> <span>Previous month</span></label>
      <span className="schedule-task-period__fixed-row"><label><input type="radio" name={radioName} checked={fixed} onChange={() => { onChange({ policy: "explicit", periods: [monthPeriod(monthValue)] }); window.requestAnimationFrame(() => monthButtonRef.current?.focus()); }} /> <span>Fixed month</span></label>
        <button ref={monthButtonRef} type="button" className="schedule-task-period__month" onClick={openPicker}><span>{monthLabel(monthValue)}</span><CalendarDays size={15} aria-hidden="true" /></button>
      </span>
      <input ref={inputRef} type="month" tabIndex={-1} aria-label="Fixed month" value={monthValue} onInput={(event) => updateMonth(event.currentTarget.value)} onChange={(event) => updateMonth(event.currentTarget.value)} />
    </span> : null}
  </span>;
}

function ProceedingPeriodEditor({ value, onChange }: { value: ScheduleTaskPeriod; onChange: (value: ScheduleTaskPeriod) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const monthValue = periodMonthValue(value);
  const openPicker = () => {
    const input = inputRef.current;
    if (!input) return;
    try { input.showPicker(); } catch { input.focus(); input.click(); }
  };
  return <span className="schedule-task-period schedule-task-period--range">
    <button type="button" aria-label={`Select start month, currently ${monthLabel(monthValue)} through the run date`} onClick={openPicker}><span>{monthLabel(monthValue)} <CalendarDays size={15} aria-hidden="true" /> &rarr; Run</span></button>
    <input ref={inputRef} type="month" tabIndex={-1} aria-label="Start month" value={monthValue} onInput={(event) => onChange({ policy: "from_month_to_run_date", periods: [monthPeriod(event.currentTarget.value)] })} onChange={(event) => onChange({ policy: "from_month_to_run_date", periods: [monthPeriod(event.currentTarget.value)] })} />
  </span>;
}

function previousMonthValue(): string {
  const date = new Date();
  date.setMonth(date.getMonth() - 1);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

function defaultProceedingPeriod(): ScheduleTaskPeriod {
  return { policy: "from_month_to_run_date", periods: [monthPeriod(previousMonthValue())] };
}

function periodMonthValue(value: ScheduleTaskPeriod): string {
  const fixed = value.periods[0] || "";
  return fixed ? `${fixed.slice(2)}-${fixed.slice(0, 2)}` : previousMonthValue();
}

function monthPeriod(month: string): string {
  return `${month.slice(5)}${month.slice(0, 4)}`;
}

function monthLabel(month: string): string {
  return new Date(`${month}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "2-digit" }).replace(" ", " '");
}
