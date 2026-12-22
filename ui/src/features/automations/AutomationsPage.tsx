import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CalendarPlus, CirclePause, MoreHorizontal, Play, RefreshCw, Settings } from "lucide-react";
import type { SelectedClient } from "../clients/records";
import { describeScheduleTrigger } from "./scheduleRecurrence";
import { fetchScheduleRuntime, runUiTool, type ScheduleEvent, type ScheduleOccurrence, type ScheduleRecord } from "./api";
import { subscribeRuntimeChanges } from "../../api/runtimeChangeStream";
import { ScheduleWizard } from "./ScheduleWizard";
import { ManageScheduleModal } from "./ManageScheduleModal";
import { ScheduleOccurrenceSummaryModal } from "./ScheduleOccurrenceSummaryModal";
import { activityAction, fetchActivity } from "../../app/activity/activityApi";
import type { ActivityRecord } from "../../app/activity/activityRecords";
import { useAppStatus } from "../../app/status/AppStatusContext";
import { reportScheduleFeedback } from "./scheduleFeedback";
import { PageHeader } from "../../shared/components/PageHeader";
import { fetchClients, fetchSegmentCatalog } from "../clients/api";
import type { ClientRecord, SegmentCatalogItem } from "../clients/records";

type ActivitySummary = ActivityRecord;
type LoadState = "loading" | "success" | "error";
type ScheduleScope = "client" | "all";

export function AutomationsPage({ selectedClient }: { selectedClient?: SelectedClient }) {
  const [schedules, setSchedules] = useState<ScheduleRecord[]>([]);
  const [occurrences, setOccurrences] = useState<Record<string, ScheduleOccurrence[]>>({});
  const [scheduleEvents, setScheduleEvents] = useState<ScheduleEvent[]>([]);
  const [schedulingAvailable, setSchedulingAvailable] = useState(false);
  const [safetyControlsAvailable, setSafetyControlsAvailable] = useState(false);
  const [schedulingMessage, setSchedulingMessage] = useState("");
  const [activities, setActivities] = useState<ActivitySummary[]>([]);
  const [wizardStep, setWizardStep] = useState<number | null>(null);
  const [managed, setManaged] = useState<ScheduleRecord | null>(null);
  const [summaryContext, setSummaryContext] = useState<{ schedule: ScheduleRecord; occurrence: ScheduleOccurrence } | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [message, setMessage] = useState("");
  const [filter, setFilter] = useState("all");
  const [scope, setScope] = useState<ScheduleScope>(() => selectedClient ? "client" : "all");
  const [query, setQuery] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuAnchor, setMenuAnchor] = useState<{ top: number; right: number } | null>(null);
  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [segments, setSegments] = useState<SegmentCatalogItem[]>([]);
  const cardRefs = useRef<Record<string, HTMLElement | null>>({});
  const pendingFocusScheduleId = useRef("");
  const loadedOnce = useRef(false);
  const refreshBusy = useRef(false);
  const refreshDirty = useRef(false);
  const { pushNotification } = useAppStatus();

  const refresh = useCallback(async () => {
    refreshDirty.current = true;
    if (refreshBusy.current) return;
    refreshBusy.current = true;
    if (!loadedOnce.current) setLoadState("loading");
    try {
      while (refreshDirty.current) {
        refreshDirty.current = false;
        const [runtime, activity] = await Promise.all([fetchScheduleRuntime(), fetchActivity("", 0, selectedClient?.clientId)]);
        setSchedules(runtime.schedules);
        setScheduleEvents(runtime.events);
        setSchedulingAvailable(runtime.scheduling_available === true);
        setSafetyControlsAvailable(runtime.safety_controls_available === true);
        setSchedulingMessage(runtime.scheduling_message);
        setOccurrences(runtime.occurrences.reduce<Record<string, ScheduleOccurrence[]>>((result, item) => { (result[item.schedule_id] ??= []).push(item); return result; }, {}));
        setActivities(activity.activities);
        loadedOnce.current = true;
        setLoadState("success");
      }
    } catch {
      if (!loadedOnce.current) setLoadState("error");
    } finally {
      refreshBusy.current = false;
      if (refreshDirty.current) void refresh();
    }
  }, [selectedClient?.clientId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => subscribeRuntimeChanges(() => void refresh()), [refresh]);

  useEffect(() => {
    setScope(selectedClient ? "client" : "all");
  }, [selectedClient?.clientId]);

  useEffect(() => {
    let active = true;
    void Promise.allSettled([fetchClients(), fetchSegmentCatalog()]).then(([clientResult, segmentResult]) => {
      if (!active) return;
      if (clientResult.status === "fulfilled") setClients(clientResult.value.clients);
      if (segmentResult.status === "fulfilled") setSegments(segmentResult.value);
    });
    return () => { active = false; };
  }, []);


  useEffect(() => {
    const focus = (event: Event) => {
      const scheduleId = event instanceof CustomEvent ? String(event.detail?.scheduleId ?? "") : "";
      window.setTimeout(() => cardRefs.current[scheduleId]?.scrollIntoView({ behavior: "smooth", block: "center" }), 80);
    };
    window.addEventListener("fulminate:focus-schedule", focus);
    return () => window.removeEventListener("fulminate:focus-schedule", focus);
  }, []);

  useEffect(() => {
    const scheduleId = pendingFocusScheduleId.current;
    if (!scheduleId || !schedules.some((schedule) => schedule.schedule_id === scheduleId)) return;
    pendingFocusScheduleId.current = "";
    window.requestAnimationFrame(() => cardRefs.current[scheduleId]?.focus());
  }, [schedules]);

  const stateFor = useCallback((schedule: ScheduleRecord) => {
    const taskIds = new Set((occurrences[schedule.schedule_id] ?? []).map((item) => item.task_id).filter(Boolean));
    const activity = activities.find((item) => item.source_type === "task" && taskIds.has(item.source_job_id) && ["action_required", "queued", "waiting_for_automation", "running", "paused"].includes(item.status))
      ?? activities.find((item) => item.source_type === "task" && taskIds.has(item.source_job_id));
    if (activity?.status === "action_required") return { key: "action", label: "Needs action", activity };
    if (activity && ["queued", "waiting_for_automation", "running"].includes(activity.status)) return { key: "running", label: "Running", activity };
    if (!schedule.enabled) return { key: "paused", label: "Paused", activity };
    return { key: "scheduled", label: "Scheduled", activity };
  }, [activities, occurrences]);

  const matchesClientScope = useCallback((schedule: ScheduleRecord) => {
    if (!selectedClient) return true;
    if (schedule.target.kind === "selection") {
      if (schedule.target.client_ids?.includes(selectedClient.clientId)) return true;
      const selectedSegmentIds = new Set(schedule.target.segment_ids ?? []);
      if (!selectedSegmentIds.size) return false;
      const selectedSegmentNames = new Set(
        segments.filter((segment) => selectedSegmentIds.has(segment.segmentId)).map((segment) => segment.displayName),
      );
      return selectedClient.segments.some((segment) => selectedSegmentNames.has(segment));
    }
    if (schedule.target.kind === "segment") return selectedClient.segments.includes(schedule.target.value ?? "");
    return schedule.target.value === selectedClient.clientId;
  }, [selectedClient, segments]);

  const shown = useMemo(() => schedules.filter((schedule) => {
    const state = stateFor(schedule).key;
    const matchesFilter = filter === "all" || filter === state;
    const matchesScope = scope === "all" || matchesClientScope(schedule);
    return matchesFilter && matchesScope && schedule.name.toLowerCase().includes(query.trim().toLowerCase());
  }), [filter, matchesClientScope, query, schedules, scope, stateFor]);
  const hasSchedulesInScope = scope === "all" || schedules.some(matchesClientScope);

  const command = async (toolName: string, schedule: ScheduleRecord) => {
    setBusy(true);
    setMessage("");
    try {
      await runUiTool(toolName, { schedule_id: schedule.schedule_id }, { approvalConfirmed: true });
      await refresh();
      await reportScheduleFeedback(pushNotification, {
        action: toolName === "run_schedule_now" ? "manual_occurrence_prepared" : toolName === "disable_schedule" ? "paused" : "enabled",
        scheduleName: schedule.name,
        outcome: "success",
      });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : "Schedule action failed.";
      setMessage(errorMessage);
      await reportScheduleFeedback(pushNotification, {
        action: toolName === "run_schedule_now" ? "manual_occurrence_prepared" : toolName === "disable_schedule" ? "paused" : "enabled",
        scheduleName: schedule.name,
        outcome: "error",
        errorMessage,
      });
    } finally {
      setBusy(false);
    }
  };
  const retryOccurrence = async (schedule: ScheduleRecord, occurrence: ScheduleOccurrence) => {
    setBusy(true);
    try {
      await runUiTool("retry_schedule_occurrence", { schedule_id: schedule.schedule_id, occurrence_id: occurrence.occurrence_id }, { approvalConfirmed: true });
      await refresh();
    } finally { setBusy(false); }
  };

  const describeTarget = (schedule: ScheduleRecord) => {
    if (schedule.target.kind !== "selection") {
      return schedule.target.kind === "segment" ? `${schedule.target.value} segment` : "1 saved client";
    }
    const clientNames = new Map(clients.map((client) => [client.clientId, client.name || client.displayName]));
    const segmentNames = new Map(segments.map((segment) => [segment.segmentId, segment.displayName]));
    const labels = [
      ...(schedule.target.client_ids ?? []).map((id) => clientNames.get(id) || id),
      ...(schedule.target.segment_ids ?? []).map((id) => segmentNames.get(id) || id),
    ];
    const visible = labels.slice(0, 3);
    const overflow = labels.length - visible.length;
    return labels.length ? `${visible.join(", ")}${overflow > 0 ? ` +${overflow}` : ""}` : "No targets";
  };

  const openDemo = async () => {
    setMenuOpen(false);
    if (!import.meta.env.DEV) return;
    const { chooseScheduleDemo, getDemoSchedule } = await import("./scheduleDemo.dev");
    const flow = chooseScheduleDemo();
    const demoSchedule = schedules[0] ?? getDemoSchedule();
    if (flow >= 1 && flow <= 4) setWizardStep(flow);
    else if (flow === 5) setManaged(demoSchedule);
    else if (flow >= 6 && flow <= 9) window.dispatchEvent(new CustomEvent("fulminate:schedule-demo", { detail: { flow, schedule: demoSchedule } }));
    else if (flow === 10) window.dispatchEvent(new Event("fulminate:schedule-settings"));
  };

  return (
    <section className="schedules-page" aria-label="Schedules">
      <PageHeader
        title={selectedClient ? "Schedules" : "All client schedules"}
        actions={[
          ...(loadState !== "success" || schedules.length > 0 ? [<button className="schedules-primary" key="add" type="button" disabled={!schedulingAvailable} onClick={() => setWizardStep(1)}><CalendarPlus size={17} /> Add New Schedule</button>] : []),
          <button className="icon-button" key="menu" type="button" aria-label="Schedule menu" aria-expanded={menuOpen} onClick={(event) => { const rect = event.currentTarget.getBoundingClientRect(); setMenuAnchor({ top: rect.bottom + 8, right: window.innerWidth - rect.right }); setMenuOpen((value) => !value); }}><MoreHorizontal size={18} /></button>,
        ]}
        search={{ placeholder: "Search schedules...", value: query, onChange: (event) => setQuery(event.target.value) }}
        filters={[["all", "All"], ["running", "Running"], ["action", "Needs Action"], ["paused", "Paused"]].map(([key, label]) => ({ label, active: filter === key, onClick: () => setFilter(key) }))}
        rowTwoEnd={selectedClient ? <div className="page-header__scope" role="group" aria-label="Show schedules for">
          <button type="button" className={scope === "client" ? "page-header__scope-button--active" : ""} aria-pressed={scope === "client"} onClick={() => setScope("client")}>Client</button>
          <button type="button" className={scope === "all" ? "page-header__scope-button--active" : ""} aria-pressed={scope === "all"} onClick={() => setScope("all")}>All</button>
        </div> : undefined}
      />
      {menuOpen && menuAnchor ? <div className="schedules-overflow__menu schedules-overflow__menu--viewport" style={{ top: menuAnchor.top, right: menuAnchor.right }}><button type="button" onClick={() => { setMenuOpen(false); window.dispatchEvent(new Event("fulminate:schedule-settings")); }}><Settings size={15} /> Notification settings</button>{import.meta.env.DEV ? <button type="button" onClick={() => void openDemo()}>Demo flows</button> : null}</div> : null}
      {message ? <p className="schedule-error" role="alert">{message}</p> : null}
      {!schedulingAvailable ? <p className="schedule-error" role="alert">{schedulingMessage}</p> : null}
      <div className="schedule-card-grid ui-four-column-grid">
        {loadState === "loading" ? <div className="schedule-empty" role="status"><RefreshCw className="schedule-loading-icon" size={28} /><h2>Loading schedules...</h2></div> : null}
        {loadState === "error" ? <div className="schedule-empty schedule-empty--error" role="alert"><h2>Schedules couldn’t be loaded</h2><p>Check the connection to the app service and try again.</p><button className="schedules-primary" type="button" onClick={() => void refresh()}><RefreshCw size={17} /> Retry</button></div> : null}
        {loadState === "success" ? shown.map((schedule) => {
          const state = stateFor(schedule);
          const latest = occurrences[schedule.schedule_id]?.[0];
          const runningOccurrence = state.activity?.source_job_id ? occurrences[schedule.schedule_id]?.find((item) => item.task_id === state.activity?.source_job_id) : undefined;
          return <article ref={(node) => { cardRefs.current[schedule.schedule_id] = node; }} className={`schedule-card schedule-card--${state.key}`} key={schedule.schedule_id} tabIndex={-1}>
            <div className="schedule-card__top"><div><h2>{schedule.name}</h2></div><span className="schedule-status">{state.label}</span></div>
            <dl><div><dt>Target</dt><dd title={describeTarget(schedule)}>{describeTarget(schedule)}</dd></div><div><dt>Recurrence</dt><dd>{describeScheduleTrigger(schedule.trigger_kind, schedule.cron, schedule.run_at)}</dd></div></dl>
            {latest && state.key !== "running" && state.key !== "action" ? <button className="schedule-card__metric schedule-card__metric--interactive" type="button" aria-label={`View last run for ${schedule.name}`} onClick={() => setSummaryContext({ schedule, occurrence: latest })}><span>Latest occurrence</span><strong>{new Date(latest.fire_time_utc).toLocaleString("en-IN")}</strong></button> : <div className="schedule-card__metric"><span>{state.key === "running" ? "Progress" : state.key === "action" ? "Attention" : "Latest occurrence"}</span><strong>{state.key === "running" ? `${state.activity?.percent ?? 0}%` : state.key === "action" ? (state.activity?.can_approve && state.activity.approval_review ? "Review and approve this run below." : state.activity?.latest_message || "GST login required") : "Not run yet"}</strong></div>}
            <div className="schedule-card__actions">
              {runningOccurrence ? <button type="button" onClick={() => setSummaryContext({ schedule, occurrence: runningOccurrence })}><RefreshCw size={15} /> View live run</button> : null}
              <button type="button" onClick={() => void command("run_schedule_now", schedule)} disabled={busy || !schedulingAvailable} title="Creates a new manual occurrence using today's execution context"><Play size={15} /> Run now</button>
              <button type="button" onClick={() => void command(schedule.enabled ? "disable_schedule" : "enable_schedule", schedule)} disabled={busy || !(schedule.enabled ? safetyControlsAvailable : schedulingAvailable)}>{schedule.enabled ? <CirclePause size={15} /> : <Play size={15} />}{schedule.enabled ? "Pause" : "Enable"}</button>
              <button type="button" onClick={() => setManaged(schedule)}><Settings size={15} /> Manage</button>
            </div>
            {state.activity?.can_approve && state.activity.approval_review ? <div className="schedule-inline-approval"><strong>Final approval required</strong><p>{state.activity.approval_review.target_count} unique clients · {state.activity.approval_review.periods.join(", ")}</p>{state.activity.approval_review.target_resolution_note ? <small>{state.activity.approval_review.target_resolution_note}</small> : null}<div><button type="button" onClick={() => void activityAction(state.activity!.activity_id, "reject").then(refresh)}>Reject</button><button className="schedules-primary" type="button" onClick={() => void activityAction(state.activity!.activity_id, "approve").then(refresh)}>Approve all {state.activity.approval_review.target_count}</button></div></div> : null}
          </article>;
        }) : null}
        {loadState === "success" && shown.length === 0 && (schedules.length > 0 || schedulingAvailable) ? (
          <div className="schedule-empty">
            {schedules.length === 0 ? <><CalendarPlus size={28} /><h2>No schedules yet</h2><p>Create a GSTR 2B schedule to automate future downloads.</p><button className="schedules-primary" type="button" onClick={() => setWizardStep(1)}><CalendarPlus size={17} /> Add New Schedule</button></>
              : !hasSchedulesInScope ? <><CalendarPlus size={28} /><h2>No schedules in this view</h2><p>Switch to All schedules to view every saved schedule.</p></>
              : <><h2>No matching schedules</h2><p>Try changing the search or status filter.</p></>}
          </div>
        ) : null}
      </div>
      {wizardStep ? <ScheduleWizard selectedClient={selectedClient} initialStep={wizardStep} onClose={() => setWizardStep(null)} onCreated={async () => { setWizardStep(null); await refresh(); }} /> : null}
      {managed ? <ManageScheduleModal schedule={managed} occurrences={occurrences[managed.schedule_id] ?? []} events={scheduleEvents.filter((event) => event.schedule_id === managed.schedule_id)} schedulingAvailable={schedulingAvailable} schedulingMessage={schedulingMessage} onClose={() => setManaged(null)} onChanged={async () => { setManaged(null); await refresh(); }} onDeleted={(scheduleId) => { const index = schedules.findIndex((schedule) => schedule.schedule_id === scheduleId); pendingFocusScheduleId.current = schedules[index + 1]?.schedule_id ?? schedules[index - 1]?.schedule_id ?? ""; }} onViewOccurrence={(occurrence) => { setManaged(null); setSummaryContext({ schedule: managed, occurrence }); }} /> : null}
      {summaryContext ? <ScheduleOccurrenceSummaryModal schedule={summaryContext.schedule} occurrenceId={summaryContext.occurrence.occurrence_id} schedulingAvailable={schedulingAvailable} onClose={() => setSummaryContext(null)} onRunNow={() => command("run_schedule_now", summaryContext.schedule)} onRetry={() => retryOccurrence(summaryContext.schedule, summaryContext.occurrence)} /> : null}
    </section>
  );
}
