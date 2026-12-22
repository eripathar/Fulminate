import type { ActivityState, WorkflowProgress } from "../shared/workflowProgress";

const stages = [
  ["check", "Check this portable copy"],
  ["python", "Prepare Python"],
  ["dependencies", "Install dependencies"],
  ["verify", "Verify setup"],
] as const;

export type SetupState = "idle" | "running" | "stopping" | "complete" | "failed" | "cancelled";
export type StageObservation = { key: string; at: number };

export function setupProgress(observed: readonly StageObservation[], state: SetupState, now: number) {
  const current = observed[observed.length - 1]?.key ?? null;
  const activities = stages.map(([key, message]) => {
    const index = observed.findIndex(stage => stage.key === key);
    const stage = observed[index];
    let rowState: ActivityState = state === "complete" ? "skipped" : "upcoming";
    if (stage) {
      rowState = "completed";
      if (key === current && state !== "complete" && state !== "idle") {
        rowState = state === "cancelled" ? "stopped" : state;
      }
    }
    const duration = stage ? (observed[index + 1]?.at ?? now) - stage.at : undefined;
    return { key, message, state: rowState, duration };
  });
  return {
    current,
    needs_attention: false,
    activities,
  } satisfies WorkflowProgress;
}

export function formatSetupDuration(milliseconds: number) {
  const seconds = Math.floor(milliseconds / 1000);
  if (milliseconds > 0 && seconds === 0) return "<1 s";
  const minutes = Math.floor(seconds / 60);
  if (minutes >= 60) return `${Math.floor(minutes / 60)} h ${minutes % 60} m ${seconds % 60} s`;
  return minutes ? `${minutes} m ${seconds % 60} s` : `${seconds} s`;
}
