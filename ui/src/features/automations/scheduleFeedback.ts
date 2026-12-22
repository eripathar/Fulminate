import type { AppNotificationOptions } from "../../app/status/AppStatusContext";
import { publishScheduleFeedback, type ScheduleFeedbackAction, type ScheduleFeedbackOutcome } from "./api";

type PushNotification = (message: string, options?: AppNotificationOptions) => void;

export async function reportScheduleFeedback(
  pushNotification: PushNotification,
  input: {
    action: ScheduleFeedbackAction;
    scheduleName: string;
    outcome: ScheduleFeedbackOutcome;
    errorMessage?: string;
  },
): Promise<void> {
  const fallbackTitle = input.outcome === "error" ? "Schedule action failed" : "Schedule updated";
  const fallbackMessage = input.outcome === "error"
    ? `${fallbackTitle}: ${input.scheduleName}. ${input.errorMessage ?? ""}`.trim()
    : `${fallbackTitle}: ${input.scheduleName}.`;
  try {
    const notification = await publishScheduleFeedback(input);
    pushNotification(notification.message, { severity: notification.severity, destination: "activity_notifications" });
  } catch {
    pushNotification(fallbackMessage, { severity: input.outcome === "error" ? "error" : "success", destination: "activity_notifications" });
  }
}
