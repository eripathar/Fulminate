import { requestJson } from "../../api/client";

export type Gstr9JobStatus = {
  status: "running" | "done" | "error";
  message: string;
  files: string[];
  errors: string[];
};

const GSTR9_STATUS_POLL_MS = 1000;

export async function startGstr9Download(sessionId: string, signal?: AbortSignal): Promise<{ job_id: string }> {
  return requestJson<{ job_id: string }>("/gstr9/start", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId }),
    signal,
  });
}

export async function waitForGstr9Download(jobId: string, signal: AbortSignal): Promise<Gstr9JobStatus> {
  for (;;) {
    signal.throwIfAborted();
    const job = await requestJson<Gstr9JobStatus>(`/gstr9/status/${encodeURIComponent(jobId)}`, { signal });
    signal.throwIfAborted();
    if (job.status !== "running") return job;
    await new Promise<void>((resolve, reject) => {
      const finish = () => { signal.removeEventListener("abort", abort); resolve(); };
      const timer = setTimeout(finish, GSTR9_STATUS_POLL_MS);
      const abort = () => { clearTimeout(timer); reject(new DOMException("Observation stopped.", "AbortError")); };
      signal.addEventListener("abort", abort, { once: true });
      if (signal.aborted) abort();
    });
  }
}
