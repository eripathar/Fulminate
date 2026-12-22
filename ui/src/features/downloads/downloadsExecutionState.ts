import type { ActiveDownloadConflict } from "./api";
import type { DownloadJobStatus } from "./records";

type ExecutionSummary = {
  isOpen: boolean;
  isRunning: boolean;
  isCancelling: boolean;
  title: string;
  message: string;
  errors: string[];
  completedBatches: number;
  totalBatches: number;
  filesDownloaded: number;
  stats: { downloaded: number; skippedExisting: number; skipped?: number; overwritten: number; failed: number };
  itemResults: DownloadJobStatus["itemResults"];
  activeDownload?: ActiveDownloadConflict;
  filingPrompt?: { jobId: string; decisionId: string; message: string; retrySave?: boolean };
};

type StatusCard = {
  tone: "idle" | "working" | "success" | "error";
  title: string;
  message: string;
};

function createState<T>(value: T) {
  const listeners = new Set<() => void>();
  return {
    read: () => value,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    set(update: T | ((previous: T) => T)) {
      const next = typeof update === "function" ? (update as (previous: T) => T)(value) : update;
      if (Object.is(next, value)) return;
      value = next;
      for (const listener of listeners) listener();
    },
  };
}

function createDownloadsExecutionState() {
  return {
    summary: createState<ExecutionSummary>({
      isOpen: false, isRunning: false, isCancelling: false,
      title: "No active download",
      message: "Select cells in the matrix to build a download job.",
      errors: [], completedBatches: 0, totalBatches: 0, filesDownloaded: 0,
      stats: { downloaded: 0, skippedExisting: 0, overwritten: 0, failed: 0 },
      itemResults: {},
    }),
    statusCard: createState<StatusCard>({
      tone: "idle", title: "Ready", message: "Select return cells to start a download.",
    }),
    filingReplyBusy: createState(false),
    activeJobIdRef: { current: null as string | null },
    replacementDecisionRef: { current: null as ((replace: boolean) => void) | null },
  };
}

export type DownloadsExecutionState = ReturnType<typeof createDownloadsExecutionState>;

export function createWorkspaceDownloadStates() {
  const byClient = new Map<string, DownloadsExecutionState>();
  return (clientId: string) => {
    let state = byClient.get(clientId);
    if (!state) {
      state = createDownloadsExecutionState();
      byClient.set(clientId, state);
    }
    return state;
  };
}
