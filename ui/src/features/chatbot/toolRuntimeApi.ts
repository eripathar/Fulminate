import { requestJson } from "../../api/client";
import type { TaskOutcome } from "../../app/activity/activityRecords";
import {
  isTaskInProgress,
  type DispatchReceipt,
  type PublicApprovalStatus,
  type PublicTaskStatus,
} from "../../shared/taskStatus";

export type { DispatchReceipt } from "../../shared/taskStatus";

export type Task = {
  task_id: string;
  status: PublicTaskStatus;
  status_message: string;
  approval_status: PublicApprovalStatus;
  next_step: string;
  safe_summary: Record<string, unknown>;
  outcomes: TaskOutcome[];
};

export type TaskDetails = {
  task: Task;
  items: Array<Record<string, unknown>>;
  automation_blocker: {
    blocker_task_id: string;
    blocker_status: string;
    resolution: string;
  } | null;
};

export async function submitChatToolCall(payload: {
  toolName: string;
  sourceRequestId: string;
  arguments: Record<string, unknown>;
  selectedClientId?: string;
  topbarPeriods?: string[];
}): Promise<DispatchReceipt> {
  return await requestJson<DispatchReceipt>("/api/tools/calls", {
    method: "POST",
    body: JSON.stringify({
      tool_name: payload.toolName,
      source_request_id: payload.sourceRequestId,
      arguments: payload.arguments,
      context: {
        selected_client_id: payload.selectedClientId ?? "",
        topbar_periods: payload.topbarPeriods ?? [],
      },
    }),
  });
}

export async function approveTask(taskId: string): Promise<DispatchReceipt> {
  return await requestJson<DispatchReceipt>(`/api/tools/tasks/${encodeURIComponent(taskId)}/approve`, {
    method: "POST",
  });
}

export async function rejectTask(taskId: string): Promise<DispatchReceipt> {
  return await requestJson<DispatchReceipt>(`/api/tools/tasks/${encodeURIComponent(taskId)}/reject`, {
    method: "POST",
  });
}

export async function fetchTask(taskId: string): Promise<Task> {
  const response = await requestJson<TaskDetails>(
    `/api/tools/tasks/${encodeURIComponent(taskId)}`,
  );
  return response.task;
}

export async function resolveAutomationHold(
  taskId: string,
  action: "pause" | "cancel" | "wait",
): Promise<DispatchReceipt> {
  return await requestJson<DispatchReceipt>(
    `/api/tools/tasks/${encodeURIComponent(taskId)}/automation-hold`,
    { method: "POST", body: JSON.stringify({ action }) },
  );
}

export async function cancelTask(taskId: string): Promise<DispatchReceipt> {
  return await requestJson<DispatchReceipt>(`/api/tools/tasks/${encodeURIComponent(taskId)}/cancel`, {
    method: "POST",
  });
}

export async function waitForTask(
  taskId: string,
  onProgress: (message: string) => void,
): Promise<Task> {
  for (;;) {
    const task = await fetchTask(taskId);
    if (!isTaskInProgress(task.status)) {
      return task;
    }
    onProgress(task.status_message || "Task is active.");
    await new Promise((resolve) => window.setTimeout(resolve, 900));
  }
}
