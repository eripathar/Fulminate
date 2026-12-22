import type {
  ChatMessage,
  ChatPlan,
  ConversationChoice,
  ConversationEvent,
  PendingToolReview,
} from "./records";
import { waitForTask } from "./toolRuntimeApi";
import { isTaskCompleted } from "../../shared/taskStatus";

export const ASSISTANT_WELCOME =
  "Hi. I can help with clients, periods, downloads, Conso, ledgers, nil GSTR-1 preparation, and portal actions.";

export type PendingProtocol = {
  kind: "clarification" | "confirmation";
  responseId: string;
  interactionId: string;
  parentTurnId: string;
  choices: ConversationChoice[];
};

export type ChatbotOverlayHostProps = {
  workspace: any;
  portal: any;
  navigation: any;
  dashboardConso: any;
  dashboardLedgers: any;
  latestStatusMessage: string;
  fromMonth: string;
  toMonth: string;
  setRange: (fromMonth: string, toMonth: string) => void;
  postStatus: (category: any, message: string) => void;
  downloadPwAvailable: boolean;
  ledgersAvailable: boolean;
};

export function clientChoicePlan(choice: ConversationChoice): ChatPlan {
  return {
    action: "select_client",
    message: `Switch to ${choice.label}.`,
    params: { client_name: choice.label },
    approvalRequired: false,
  };
}

export async function applyTaskEvent(
  event: Extract<ConversationEvent, { type: "pending_task" | "task" }>,
  actions: {
    append: (role: ChatMessage["role"], text: string) => void;
    setBusyLabel: (message: string) => void;
    setPendingTool: (value: { taskId: string; review: PendingToolReview } | null) => void;
    setAutomationHold: (taskId: string | null) => void;
  },
): Promise<void> {
  if (event.approval_status === "pending") {
    actions.setPendingTool({ taskId: event.task_id, review: event.review });
    actions.append(
      "assistant",
      `Download ${event.review.artifact} for ${event.review.client_display_name} for ${event.review.periods.join(", ")}. Approve?`,
    );
    return;
  }
  if (event.status === "input_required") {
    actions.setAutomationHold(event.task_id);
    actions.append(
      "assistant",
      "An automated schedule is using the GST portal. Pause it after the current item, or cancel that run, to continue this download.",
    );
    return;
  }
  actions.setBusyLabel(event.message || "Download is running...");
  const task = await waitForTask(event.task_id, actions.setBusyLabel);
  actions.append(
    "assistant",
    task.status_message || (isTaskCompleted(task.status) ? "Download complete." : "Download did not complete."),
  );
}
