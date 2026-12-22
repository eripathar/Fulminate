import { requestJson } from "../../api/client";
import { subscribeRuntimeChanges } from "../../api/runtimeChangeStream";
import {
  isTaskCompleted,
  isTaskInProgress,
  type DispatchReceipt,
  type PublicTaskStatus,
} from "../../shared/taskStatus";

type AutomationTask = {
  task_id: string;
  status: PublicTaskStatus;
  status_message: string;
  safe_summary: Record<string, unknown>;
  result: Record<string, unknown>;
};

export type ScheduleRecord = {
  schedule_id: string;
  name: string;
  tool_ref: string;
  target: { kind: string; value?: string; client_ids?: string[]; segment_ids?: string[] };
  period: { policy: string; periods: string[] };
  arguments: Record<string, unknown>;
  cron: string;
  trigger_kind: "cron" | "date" | "manual";
  run_at: string;
  timezone: string;
  misfire_policy: "skip" | "run_once";
  revision: number;
  enabled: boolean;
  reminder_enabled: boolean;
  reminder_minutes: number;
  created_at: string;
  updated_at: string;
};

export type ScheduleOccurrence = {
  occurrence_id: string;
  schedule_id: string;
  revision: number;
  fire_time_utc: string;
  task_id: string;
  status: string;
  created_at: string;
  occurrence_kind: "cron" | "manual";
  periods_json: string;
  resolution_note: string;
};

export type ScheduleEvent = {
  event_id: string;
  schedule_id: string;
  event_type: "reminder" | "approval_required" | "conflict" | "startup_recovery_failed";
  fire_time_utc: string;
  due_at: string;
  payload: { task_label?: string; task_id?: string; occurrence_id?: string; blocking_task_id?: string; reason?: string };
};

export type ScheduleRuntimeSnapshot = {
  schedules: ScheduleRecord[];
  occurrences: ScheduleOccurrence[];
  events: ScheduleEvent[];
  scheduling_available: boolean;
  safety_controls_available: boolean;
  scheduling_message: string;
};

export type ScheduleOccurrenceSummaryStatus = "running" | "completed" | "partial" | "failed";
export type ScheduleSummaryDestination = "downloads" | "notices" | "appeals" | "drc03";
export type ScheduleOccurrenceSummaryRow = {
  actionKey: string;
  actionLabel: string;
  targetLabels: string[];
  targetOverflowCount: number;
  periodLabels: string[];
  periodOverflowCount: number;
  status: ScheduleOccurrenceSummaryStatus;
  destination?: ScheduleSummaryDestination;
  directArtifactId?: string;
  directArtifactIds?: string[];
  canRetry: boolean;
};
export type ScheduleClientActionStatus = ScheduleOccurrenceSummaryStatus | "pending" | "already_available" | "unavailable" | "cancelled" | "action_required" | "unknown";
export type ScheduleClientAction = Omit<ScheduleOccurrenceSummaryRow, "status"> & {
  status: ScheduleClientActionStatus;
  message: string;
};
export type ScheduleClientSummary = {
  clientId: string;
  clientName: string;
  status: ScheduleClientActionStatus;
  finished: boolean;
  counts: Partial<Record<ScheduleClientActionStatus, number>>;
  rows: ScheduleClientAction[];
};
export type ScheduleClientProgress = { finished: number; total: number; successful: number; withIssues: number };
export type ScheduleOccurrenceSummary = {
  scheduleId: string;
  occurrenceId: string;
  scheduleName: string;
  firedAt: string;
  status: ScheduleOccurrenceSummaryStatus;
  progress?: { completed: number; total: number };
  rows: ScheduleOccurrenceSummaryRow[];
  canRunNow: boolean;
  message: string;
  clients?: ScheduleClientSummary[];
  clientProgress?: ScheduleClientProgress;
};

export type ScheduleFeedbackAction = "created_and_enabled" | "updated" | "deleted" | "enabled" | "paused" | "authorized" | "manual_occurrence_prepared";
export type ScheduleFeedbackOutcome = "success" | "error";

async function waitForTask(taskId: string): Promise<AutomationTask> {
  let wake: (() => void) | null = null;
  let dirty = false;
  const unsubscribe = subscribeRuntimeChanges(() => { dirty = true; wake?.(); });
  try { for (;;) {
    const response = await requestJson<{ task: AutomationTask }>(
      `/api/tools/tasks/${encodeURIComponent(taskId)}`,
    );
    if (!isTaskInProgress(response.task.status)) {
      const safeSummary = response.task.safe_summary ?? {};
      return { ...response.task, safe_summary: safeSummary, result: safeSummary };
    }
    if (dirty) { dirty = false; continue; }
    await new Promise<void>((resolve) => { wake = resolve; if (dirty) resolve(); }).finally(() => { wake = null; dirty = false; });
  } } finally { unsubscribe(); }
}

export async function runUiTool(
  toolName: string,
  args: Record<string, unknown>,
  options: { approvalConfirmed?: boolean; sourceRequestId?: string } = {},
): Promise<AutomationTask> {
  let receipt = await requestJson<DispatchReceipt>("/api/tools/calls", {
    method: "POST",
    body: JSON.stringify({
      tool_name: toolName,
      source_request_id: options.sourceRequestId ?? crypto.randomUUID(),
      arguments: args,
    }),
  });
  if (receipt.approval_status === "pending") {
    const approved = options.approvalConfirmed
      || window.confirm(receipt.message || `Approve ${toolName.replace(/_/g, " ")}?`);
    if (!approved) {
      await requestJson<DispatchReceipt>(
        `/api/tools/tasks/${encodeURIComponent(receipt.task_id)}/reject`,
        { method: "POST" },
      );
      throw new Error("Tool call cancelled.");
    }
    receipt = await requestJson<DispatchReceipt>(
      `/api/tools/tasks/${encodeURIComponent(receipt.task_id)}/approve`,
      { method: "POST" },
    );
  }
  const task = await waitForTask(receipt.task_id);
  if (!isTaskCompleted(task.status)) {
    throw new Error(task.status_message || `${toolName} failed.`);
  }
  return task;
}

export async function listSchedules(): Promise<ScheduleRecord[]> {
  const run = await runUiTool("list_schedules", {});
  const schedules = run.safe_summary?.schedules;
  if (!Array.isArray(schedules)) {
    throw new Error("Schedules response was unavailable.");
  }
  return schedules as ScheduleRecord[];
}

export async function listSegments(): Promise<Array<{ segment_id: string; segment: string; member_count: number }>> {
  const run = await runUiTool("get_client_segments", {});
  return (run.safe_summary.segments as Array<{ segment_id: string; segment: string; member_count: number }> | undefined) ?? [];
}

export async function listScheduleEvents(): Promise<ScheduleEvent[]> {
  const run = await runUiTool("list_schedule_events", {});
  return (run.safe_summary.events as ScheduleEvent[] | undefined) ?? [];
}

export function fetchScheduleRuntime(): Promise<ScheduleRuntimeSnapshot> {
  return requestJson<ScheduleRuntimeSnapshot>("/api/activity/schedule-runtime");
}

export async function listScheduleOccurrences(scheduleId: string): Promise<ScheduleOccurrence[]> {
  const run = await runUiTool("list_schedule_occurrences", { schedule_id: scheduleId });
  return (run.safe_summary.occurrences as ScheduleOccurrence[] | undefined) ?? [];
}

export function fetchScheduleOccurrenceSummary(scheduleId: string, occurrenceId: string): Promise<ScheduleOccurrenceSummary> {
  return requestJson<ScheduleOccurrenceSummary>(
    `/api/schedules/${encodeURIComponent(scheduleId)}/occurrences/${encodeURIComponent(occurrenceId)}/summary`,
  );
}

export function openScheduleOccurrenceArtifact(scheduleId: string, occurrenceId: string, artifactId: string): Promise<{ status: "opened" }> {
  return requestJson(`/api/schedules/${encodeURIComponent(scheduleId)}/occurrences/${encodeURIComponent(occurrenceId)}/artifacts/${encodeURIComponent(artifactId)}/open`, { method: "POST" });
}

export function revealScheduleOccurrenceArtifact(scheduleId: string, occurrenceId: string, artifactId: string): Promise<{ status: "revealed" }> {
  return requestJson(`/api/schedules/${encodeURIComponent(scheduleId)}/occurrences/${encodeURIComponent(occurrenceId)}/artifacts/${encodeURIComponent(artifactId)}/reveal`, { method: "POST" });
}

export async function publishScheduleFeedback(input: {
  action: ScheduleFeedbackAction;
  scheduleName: string;
  outcome: ScheduleFeedbackOutcome;
  errorMessage?: string;
}): Promise<{ message: string; severity: "success" | "error" }> {
  const response = await requestJson<{ notification: { message: string; severity: "success" | "error" } }>("/api/activity/schedule-feedback", {
    method: "POST",
    body: JSON.stringify({
      action: input.action,
      schedule_name: input.scheduleName,
      outcome: input.outcome,
      error_message: input.errorMessage ?? "",
    }),
  });
  window.dispatchEvent(new Event("fulminate:activity-notifications-updated"));
  return response.notification;
}
