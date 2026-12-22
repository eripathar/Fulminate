import { publishActivityNotification } from "../../app/activity/activityApi";
import type { AppNotificationOptions } from "../../app/status/AppStatusContext";
import type { DownloadJobStatus } from "./records";

export function draftDiscardMessages(itemResults: DownloadJobStatus["itemResults"]): string[] {
  return Object.values(itemResults)
    .filter((item) => item.status === "failed" && /still a draft, so the JSON was discarded/i.test(item.error || item.message))
    .map((item) => item.error || item.message);
}

export async function notifyDiscardedGstr3bDrafts(
  messages: Iterable<string>,
  pushNotification: (message: string, options?: AppNotificationOptions) => void,
): Promise<void> {
  const uniqueMessages = Array.from(new Set(messages));
  if (!uniqueMessages.length) return;

  const message = uniqueMessages.join("\n");
  try {
    const notification = await publishActivityNotification({
      title: "GSTR-3B draft discarded",
      message,
      severity: "warning",
      eventType: "gstr3b_draft_discarded",
    });
    pushNotification(notification.message, {
      severity: notification.severity,
      destination: "activity_notifications",
      dismissAfterMs: null,
    });
  } catch {
    pushNotification(message, { severity: "error", dismissAfterMs: null });
  }
}
