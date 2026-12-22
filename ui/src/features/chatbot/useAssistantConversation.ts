import { useCallback, useState } from "react";
import type { ChatMessage, PendingToolReview } from "./records";
import {
  approveTask,
  rejectTask,
  resolveAutomationHold,
  waitForTask,
} from "./toolRuntimeApi";
import { isTaskCompleted } from "../../shared/taskStatus";

type PendingTool = { taskId: string; review: PendingToolReview };

export function useAssistantConversation(
  append: (role: ChatMessage["role"], text: string) => void,
  setBusy: (busy: boolean) => void,
  setBusyLabel: (message: string) => void,
) {
  const [pendingTool, setPendingTool] = useState<PendingTool | null>(null);
  const [automationHoldRunId, setAutomationHoldRunId] = useState<string | null>(null);

  const approvePendingTool = useCallback(async () => {
    if (!pendingTool) return;
    setBusy(true);
    setBusyLabel("Starting download...");
    try {
      const receipt = await approveTask(pendingTool.taskId);
      if (receipt.approval_status === "pending") {
        append("assistant", receipt.message || "Review the updated approval.");
        return;
      }
      setPendingTool(null);
      if (receipt.status === "input_required") {
        setAutomationHoldRunId(receipt.task_id);
        append(
          "assistant",
          "An automated schedule is using the GST portal. Pause it after the current item, or cancel that run, to continue this download.",
        );
        return;
      }
      const run = await waitForTask(receipt.task_id, setBusyLabel);
      append(
        "assistant",
        run.status_message || (isTaskCompleted(run.status) ? "Download complete." : "Download did not complete."),
      );
    } catch (error) {
      append("assistant", error instanceof Error ? error.message : "Approval failed.");
    } finally {
      setBusyLabel("");
      setBusy(false);
    }
  }, [append, pendingTool, setBusy, setBusyLabel]);

  const rejectPendingTool = useCallback(async () => {
    const current = pendingTool;
    setPendingTool(null);
    if (current) await rejectTask(current.taskId).catch(() => undefined);
    append("assistant", "Cancelled.");
  }, [append, pendingTool]);

  const continueAfterAutomation = useCallback(async (action: "pause" | "cancel") => {
    const taskId = automationHoldRunId;
    if (!taskId) return;
    setAutomationHoldRunId(null);
    setBusy(true);
    setBusyLabel(
      action === "pause"
        ? "Waiting for the current scheduled item..."
        : "Cancelling automated run...",
    );
    try {
      const receipt = await resolveAutomationHold(taskId, action);
      const run = await waitForTask(
        receipt.task_id,
        setBusyLabel,
      );
      append(
        "assistant",
        run.status_message || (isTaskCompleted(run.status) ? "Download complete." : "Download did not complete."),
      );
    } catch (error) {
      append(
        "assistant",
        error instanceof Error ? error.message : "The automated run could not be changed.",
      );
    } finally {
      setBusyLabel("");
      setBusy(false);
    }
  }, [append, automationHoldRunId, setBusy, setBusyLabel]);

  const clearToolState = useCallback(() => {
    setPendingTool(null);
    setAutomationHoldRunId(null);
  }, []);

  return {
    pendingTool,
    setPendingTool,
    automationHoldRunId,
    setAutomationHoldRunId,
    approvePendingTool,
    rejectPendingTool,
    continueAfterAutomation,
    clearToolState,
  };
}
