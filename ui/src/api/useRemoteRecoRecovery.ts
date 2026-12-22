import { useEffect, useRef } from "react";
import { requestJson } from "./client";
import { isRemoteBrowser } from "./runtimeMode";

/** Restore transport references; the existing workflow owns polling and review. */
export function useRemoteRecoRecovery(clientId: string, kind: string, resume: (jobId: string) => Promise<void>, onError: (message: string) => void) {
  const callback = useRef(resume);
  callback.current = resume;
  const error = useRef(onError);
  error.current = onError;
  useEffect(() => {
    if (!clientId) return;
    let disposed = false;
    const lookup = isRemoteBrowser()
      ? requestJson<{ jobs: { job_id: string; client_id: string; kind: string; reco_kind: string; status: string }[] }>("/api/remote/operations")
        .then(({ jobs }) => jobs.find((job) => job.client_id === clientId && job.kind === "reco" && job.reco_kind === kind && ["running", "stopping", "awaiting_input"].includes(job.status))?.job_id)
      : requestJson<{ job_id: string | null }>(`/api/reco/review/active/${encodeURIComponent(clientId)}/${encodeURIComponent(kind)}`).then((result) => result.job_id);
    void lookup.then(async (jobId) => {
      if (jobId && !disposed) await callback.current(jobId);
    }).catch(() => { if (!disposed) error.current("Could not restore reconciliation. Check Activity before starting again."); });
    return () => { disposed = true; };
  }, [clientId, kind]);
}

export function useWaitingRecoRun(jobId: string | null, onStopped: () => void) {
  const stopped = useRef(onStopped);
  stopped.current = onStopped;
  useEffect(() => {
    if (!jobId || isRemoteBrowser()) return;
    let disposed = false;
    const timer = window.setInterval(() => {
      void requestJson<{ status: string }>(`/api/reco/job/${encodeURIComponent(jobId)}`).then((result) => {
        if (!disposed && result.status === "stopped") stopped.current();
      }).catch(() => undefined);
    }, 1200);
    return () => { disposed = true; window.clearInterval(timer); };
  }, [jobId]);
}
