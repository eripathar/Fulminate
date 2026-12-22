import { requestJson } from "../../api/client";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { downloadRemoteFile } from "../../api/remoteTransfers";
import type { RemoteOutput } from "../../api/remoteOutputPaths";
import type { ActivityRecord, ActivitySnapshot } from "./activityRecords";
import type { DispatchReceipt } from "../../shared/taskStatus";

export type ActivityActionResponse = {
  ok: boolean;
  result?: DispatchReceipt;
};

export function fetchActivity(currentGstin: string, revision = 0, currentClientId = "") {
  const query = new URLSearchParams({ current_gstin: currentGstin, current_client_id: currentClientId, revision: String(revision) });
  return requestJson<ActivitySnapshot>(`/api/activity?${query}`);
}

export function fetchTaskActivity(taskId: string) {
  return requestJson<ActivityRecord>(`/api/activity/tasks/${encodeURIComponent(taskId)}`);
}

export function activityAction(activityId: string, action: "approve" | "reject" | "cancel" | "retry", body?: object) {
  if (isRemoteBrowser()) {
    if (action !== "cancel") throw new Error("This action is unavailable remotely.");
    return requestJson<ActivityActionResponse>(`/api/remote/activity/${encodeURIComponent(activityId)}/cancel`, { method: "POST", body: "{}" });
  }
  return requestJson<ActivityActionResponse>(`/api/activity/${encodeURIComponent(activityId)}/${action}`, {
    method: "POST", ...(body ? { body: JSON.stringify(body) } : {}),
  });
}

export async function openActivity(activityId: string, target: "file" | "folder", clientId = "") {
  if (isRemoteBrowser()) {
    if (target !== "file" || !clientId) throw new Error("Select a customer's completed result to download it.");
    const response = await requestJson<{ outputs: RemoteOutput[] }>(
      `/api/remote/activity/${encodeURIComponent(activityId)}/outputs?client_id=${encodeURIComponent(clientId)}`,
    );
    if (!response.outputs.length) throw new Error("This activity has no generated file to download.");
    for (const file of response.outputs) await downloadRemoteFile(file.file_id, { client_id: clientId });
    return;
  }
  return requestJson(`/api/activity/${encodeURIComponent(activityId)}/open`, {
    method: "POST",
    body: JSON.stringify({ target }),
  });
}

export function markActivityRead(upToNotificationId: number) {
  return requestJson("/api/activity/notifications/read", {
    method: "POST",
    body: JSON.stringify({ up_to_notification_id: upToNotificationId }),
  });
}

export function clearCompletedActivities() {
  return requestJson("/api/activity/completed", { method: "DELETE" });
}

export function clearActivityNotifications() {
  return requestJson("/api/activity/notifications", { method: "DELETE" });
}

export function publishActivityNotification(input: {
  title: string;
  message: string;
  severity: "info" | "success" | "warning" | "error";
  eventType: string;
}) {
  return requestJson<{ notification: { message: string; severity: "success" | "error" } }>("/api/activity/notifications", {
    method: "POST",
    body: JSON.stringify({
      title: input.title,
      message: input.message,
      severity: input.severity,
      event_type: input.eventType,
    }),
  }).then((response) => {
    window.dispatchEvent(new Event("fulminate:activity-notifications-updated"));
    return response.notification;
  });
}
