import { useEffect, useRef } from "react";
import { requestJson } from "../../api/client";
import { showNativeNotification } from "../../lib/native";
import {
  isTaskCompleted,
  type PublicApprovalStatus,
  type PublicTaskStatus,
} from "../../shared/taskStatus";
import { subscribeRuntimeChanges } from "../../api/runtimeChangeStream";

type TaskSummary = {
  task_id: string;
  tool_ref: string;
  status: PublicTaskStatus;
  approval_status: PublicApprovalStatus;
};

export function useTaskNotifications(): void {
  const states = useRef<Map<string, Pick<TaskSummary, "status" | "approval_status">> | null>(null);

  useEffect(() => {
    let disposed = false;
    let busy = false;
    let dirty = false;

    const poll = async () => {
      dirty = true;
      if (busy) return;
      busy = true;
      try {
        while (dirty && !disposed) {
          dirty = false;
          const response = await requestJson<{ tasks: TaskSummary[] }>("/api/tools/tasks?limit=100");
          if (disposed) return;
          const nextStates = new Map(response.tasks.map((task) => [
            task.task_id,
            { status: task.status, approval_status: task.approval_status },
          ]));
          if (states.current !== null) for (const task of response.tasks) {
            const previous = states.current.get(task.task_id);
            if (!previous || (previous.status === task.status && previous.approval_status === task.approval_status)) continue;
            const title = task.approval_status === "pending" || task.status === "input_required"
              ? "Fulminate needs attention"
              : isTaskCompleted(task.status) ? "Fulminate task complete" : "";
            if (title && (document.hidden || !document.hasFocus())) {
              void showNativeNotification(title, task.tool_ref.split("@")[0].replace(/_/g, " "));
            }
          }
          states.current = nextStates;
        }
      } catch {
        // The normal startup gate handles backend availability.
      } finally {
        busy = false;
        if (dirty && !disposed) void poll();
      }
    };

    const unsubscribe = subscribeRuntimeChanges(() => void poll());
    void poll();
    return () => {
      disposed = true;
      unsubscribe();
    };
  }, []);
}
