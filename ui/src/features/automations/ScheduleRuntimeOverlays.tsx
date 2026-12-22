import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Bell, CalendarClock, LogIn, X } from "lucide-react";
import { fetchActivity } from "../../app/activity/activityApi";
import { showNativeNotification } from "../../lib/native";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { fetchScheduleRuntime, runUiTool, type ScheduleRecord } from "./api";
import { subscribeRuntimeChanges } from "../../api/runtimeChangeStream";
import { dismissScheduleAction, isScheduleActionDismissed, readSchedulePreferences } from "./schedulePreferences";

type NoticeKind = "pre-run" | "action" | "login" | "catchup" | "conflict";
type RuntimeNotice = { kind: NoticeKind; schedule: ScheduleRecord | null; message?: string; occurrenceId?: string; taskId?: string };

export function ScheduleRuntimeOverlays({ onOpenSchedule, onOpenLogin }: {
  currentClientId: string; onOpenSchedule: (scheduleId: string) => void; onOpenLogin: () => void;
}) {
  const [notice, setNotice] = useState<RuntimeNotice | null>(null);
  const noticeRef = useRef<RuntimeNotice | null>(null);
  const checkingRuntime = useRef(false);
  const seenActions = useRef(new Set<string>());
  const seenEvents = useRef(new Set<string>());
  useEffect(() => { noticeRef.current = notice; }, [notice]);
  const checkRuntime = useCallback(async () => {
    if (checkingRuntime.current) return;
    checkingRuntime.current = true;
    try {
      const [runtime, activity] = await Promise.all([fetchScheduleRuntime(), fetchActivity("", 0)]);
      const runToSchedule = new Map(runtime.occurrences.filter((item) => item.task_id).map((item) => [item.task_id, runtime.schedules.find((schedule) => schedule.schedule_id === item.schedule_id)] as const));
      const action = activity.activities.find((item) => item.source_type === "task" && item.status === "action_required" && runToSchedule.has(item.source_job_id) && !isScheduleActionDismissed(item.source_job_id));
      if (action && !action.can_approve && !seenActions.current.has(action.activity_id)) {
        seenActions.current.add(action.activity_id);
        setNotice({ kind: "action", schedule: runToSchedule.get(action.source_job_id) ?? null, message: action.latest_message, taskId: action.source_job_id });
        if (document.hidden || !document.hasFocus()) void showNativeNotification("Fulminate needs attention", runToSchedule.get(action.source_job_id)?.name || "Scheduled task");
        return;
      }
      if (noticeRef.current) return;
      const preferences = readSchedulePreferences();
      const event = runtime.events.find((item) => ["reminder", "conflict"].includes(item.event_type)
        && (item.event_type !== "reminder" || preferences.remindersEnabled)
        && !seenEvents.current.has(item.event_id));
      if (!event) return;
      seenEvents.current.add(event.event_id);
      const schedule = runtime.schedules.find((item) => item.schedule_id === event.schedule_id) ?? null;
      setNotice({ kind: event.event_type === "conflict" ? "conflict" : "pre-run", schedule, occurrenceId: event.payload.occurrence_id });
      if (preferences.nativeNotifications && (document.hidden || !document.hasFocus())) void showNativeNotification(event.event_type === "conflict" ? "Schedule needs a decision" : "Schedule starting soon", schedule?.name || "Scheduled task");
    } finally {
      checkingRuntime.current = false;
    }
  }, []);
  useEffect(() => { void checkRuntime().catch(() => undefined); return subscribeRuntimeChanges(() => void checkRuntime().catch(() => undefined)); }, [checkRuntime]);
  useEffect(() => {
    const refreshWhenVisible = () => { if (!document.hidden) void checkRuntime().catch(() => undefined); };
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => document.removeEventListener("visibilitychange", refreshWhenVisible);
  }, [checkRuntime]);
  useEffect(() => {
    const login = (event: Event) => setNotice({ kind: "login", schedule: null, message: event instanceof CustomEvent ? String(event.detail?.scheduleId ?? "") : "" });
    const demo = (event: Event) => { const detail = event instanceof CustomEvent ? event.detail as { flow?: number; schedule?: ScheduleRecord } : {}; const kind: NoticeKind = detail.flow === 6 ? "pre-run" : detail.flow === 7 ? "action" : detail.flow === 8 ? "login" : "catchup"; setNotice({ kind, schedule: detail.schedule ?? null, message: kind === "action" ? "CAPTCHA required before portal work can continue." : "" }); };
    window.addEventListener("fulminate:schedule-login", login); window.addEventListener("fulminate:schedule-demo", demo);
    return () => { window.removeEventListener("fulminate:schedule-login", login); window.removeEventListener("fulminate:schedule-demo", demo); };
  }, []);
  const dismissNotice = () => { if (notice?.kind === "action" && notice.taskId) dismissScheduleAction(notice.taskId); setNotice(null); };
  const viewSchedule = () => { const id = notice?.schedule?.schedule_id || notice?.message || ""; dismissNotice(); onOpenSchedule(id); };
  return <>{notice?.kind === "pre-run" ? <div className="schedule-runtime-toast" role="status"><Bell size={20} /><div><span>Starting soon</span><strong>{notice.schedule?.name || "GSTR 2B schedule"}</strong><small>Scheduled reminder</small></div><button type="button" onClick={viewSchedule}>View schedule</button><button className="icon-button" type="button" aria-label="Dismiss reminder" onClick={() => setNotice(null)}><X size={16} /></button></div> : null}{notice && notice.kind !== "pre-run" ? <RuntimeDialog notice={notice} onClose={dismissNotice} onOpenSchedule={viewSchedule} onOpenLogin={() => { dismissNotice(); onOpenLogin(); }} /> : null}</>;
}

function RuntimeDialog({ notice, onClose, onOpenSchedule, onOpenLogin }: { notice: RuntimeNotice; onClose: () => void; onOpenSchedule: () => void; onOpenLogin: () => void }) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  const action = notice.kind === "action", login = notice.kind === "login", conflict = notice.kind === "conflict";
  const resolveConflict = (choice: "wait" | "stop_and_review" | "skip") => void runUiTool("resolve_schedule_conflict", { occurrence_id: notice.occurrenceId, action: choice }, { approvalConfirmed: true }).then(onClose);
  const title = conflict ? "This schedule is still running" : action ? "This schedule needs your attention" : login ? "Complete CAPTCHA in the GST login window" : "Missed schedule catchup";
  const text = conflict ? "The next scheduled run is ready and will continue after the current run finishes." : action ? notice.message || "The backend reported that this run needs user action." : login ? "Completing login restores portal access. Return to Schedules and retry blocked clients; successful items stay unchanged." : "Safe catchup requires a backend-issued occurrence and never executes automatically.";
  return <div className="schedule-modal-backdrop"><section ref={modalRef} className="schedule-modal schedule-runtime-dialog" role="dialog" aria-modal="true" aria-labelledby="schedule-runtime-title" tabIndex={-1}><header><div><span>{action || conflict ? "Action required" : login ? "GST portal access" : "Catchup review"}</span><h2 id="schedule-runtime-title">{title}</h2></div><button className="icon-button" type="button" aria-label="Close" onClick={onClose}><X size={18} /></button></header><div className="schedule-modal__body"><div className="schedule-notice">{action || conflict ? <AlertTriangle size={21} /> : login ? <LogIn size={21} /> : <CalendarClock size={21} />}<div><strong>{notice.schedule?.name || "GSTR 2B schedule"}</strong><p>{text}</p></div></div></div><footer><button type="button" onClick={onClose}>Close</button>{conflict ? <><button type="button" onClick={() => resolveConflict("skip")}>Skip</button><button type="button" onClick={() => resolveConflict("wait")}>Wait</button><button className="schedules-primary" type="button" onClick={() => resolveConflict("stop_and_review")}>Stop current & review new</button></> : null}{action ? <button type="button" onClick={onOpenSchedule}>View schedule</button> : null}{login || action ? <button className="schedules-primary" type="button" onClick={onOpenLogin}>Open GST login</button> : null}</footer></section></div>;
}
