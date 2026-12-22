import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import type { RecoJobStatus } from "../../records";
import type { RecoRunningState } from "../../useRecoRunState";
export type { RecoRunningState } from "../../useRecoRunState";

export const STARTING_RECONCILIATION: RecoRunningState = {
  title: "Running reconciliation", statusLine: "Starting reconciliation...", stopDisabled: true,
};

type PollOptions = {
  jobId: string; title: string; runToken: number; onSuccess?: "start-matching" | "hold-completion"; pageTitle: string;
  getJob: (jobId: string) => Promise<RecoJobStatus>;
  activeRunTokenRef: MutableRefObject<number>;
  activeRecoJobIdRef: MutableRefObject<string | null>;
  stopRequestedRef: MutableRefObject<boolean>;
  setRunningState: Dispatch<SetStateAction<RecoRunningState | null>>;
  setIsStoppingReco: Dispatch<SetStateAction<boolean>>;
  setPageNote: Dispatch<SetStateAction<string>>;
  pushStatus: (category: "CONSO_PROGRESS", message: string) => void;
  onTemporarySourcesFinished?: () => Promise<void>;
};

export async function pollSharedRecoJob({ jobId, title, runToken, onSuccess, pageTitle, getJob,
  activeRunTokenRef, activeRecoJobIdRef, stopRequestedRef, setRunningState, setIsStoppingReco,
  setPageNote, pushStatus, onTemporarySourcesFinished }: PollOptions): Promise<RecoJobStatus | null> {
    for (;;) {
      if (activeRunTokenRef.current !== runToken) {
        return null;
      }
      const status = await getJob(jobId);
      if (activeRunTokenRef.current !== runToken) {
        return null;
      }
      if (stopRequestedRef.current) {
        setRunningState({ title, statusLine: "Cancelling reco...", logLines: status.messages, progress: status.progress });
      } else {
        setRunningState({ title, statusLine: status.lastMessage || status.message || `Running ${pageTitle} reconciliation...`, logLines: status.messages, progress: status.progress });
      }
      if (status.status === "running" || status.status === "stopping") {
        await new Promise((resolve) => window.setTimeout(resolve, 900));
        continue;
      }
      activeRecoJobIdRef.current = null;
      if (status.status === "stopped") {
        stopRequestedRef.current = false;
        setIsStoppingReco(false);
        setRunningState(null);
        setPageNote("Reco Cancelled.");
        pushStatus("CONSO_PROGRESS", "Reco Cancelled.");
        await onTemporarySourcesFinished?.();
        return status;
      }
      stopRequestedRef.current = false;
      setIsStoppingReco(false);
      const completed = status.status === "done" && status.data?.status === "success";
      if (completed && onSuccess === "hold-completion") {
        setRunningState({ title, statusLine: status.lastMessage || "Completed", logLines: status.messages, progress: status.progress });
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
      }
      setRunningState(completed && onSuccess === "start-matching" ? STARTING_RECONCILIATION : null);
      if (status.status === "error" || (status.status === "done" && (onSuccess === "hold-completion" || status.data?.data?.outputPath))) {
        await onTemporarySourcesFinished?.();
      }
      return status;
    }
}
