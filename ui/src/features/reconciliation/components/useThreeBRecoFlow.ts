import { useCallback, useEffect, useRef, useState } from "react";
import { getDownloadsJob, startDownloadsJob } from "../../downloads/api";
import type { SelectedClient } from "../../clients/records";
import type { ConsoMissingPayload } from "../../overview/consoRecords";
import { continueRecoReview, getRecoJob, openRecoPath, startRecoJob, stopRecoJob } from "../api";
import { ApiError } from "../../../api/requestTransport";
import { useRemoteRecoRecovery, useWaitingRecoRun } from "../../../api/useRemoteRecoRecovery";
import { isRemoteBrowser } from "../../../api/runtimeMode";
import type { WorkflowProgress } from "../../../shared/workflowProgress";
import type { RecoJobStatus, RecoKind } from "../records";
import { makeRecoCompletion, type RecoCompletion } from "../recoCompletion";

type Args = {
  kind: Extract<RecoKind, "gstr1_vs_3b" | "gstr3b_vs_2b">;
  selectedClient: SelectedClient;
  baseDir: string;
  periods: string[];
  ensurePortalReady: () => Promise<{ state: string; sessionId?: string | null; message: string }>;
  postStatus: (category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR", message: string) => void;
  sourcePaths: { gstr1: string[]; gstr1Pdf: string[]; gstr2b: string[]; gstr3b: string[] };
  onTemporarySourcesFinished: () => Promise<void>;
};

type RunningState = {
  jobId: string;
  statusLine: string;
  logLines?: string[];
  progress?: WorkflowProgress | null;
  statusUnavailable?: boolean;
  isStopping?: boolean;
};

type MissingState = { jobId: string; payload: ConsoMissingPayload; message: string } | null;

function sleep(ms: number) { return new Promise((resolve) => window.setTimeout(resolve, ms)); }

function isMissingJob(error: unknown) {
  return error instanceof ApiError && (error.status === 404 || error.status === 410);
}

export function useThreeBRecoFlow(args: Args) {
  const [running, setRunning] = useState<RunningState | null>(null);
  const [starting, setStarting] = useState(false);
  const mounted = useRef(true);
  const tracking = useRef(0);
  const commandPending = useRef(false);
  const [missing, setMissing] = useState<MissingState>(null);
  const [result, setResult] = useState<RecoCompletion | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const finishSources = useCallback(async () => {
    commandPending.current = true;
    try {
      await args.onTemporarySourcesFinished();
    } finally {
      commandPending.current = false;
    }
  }, [args.onTemporarySourcesFinished]);

  const finishMissingJob = useCallback(async () => {
    await finishSources();
    if (!mounted.current) return;
    setRunning(null);
    setError("This reconciliation job is no longer available. You can start a new run.");
  }, [finishSources]);

  const track = useCallback(async (jobId: string, token: number, initial?: RecoJobStatus) => {
    if (mounted.current) setRunning({ jobId, statusLine: initial?.message || "Checking reconciliation status..." });
    while (tracking.current === token) {
      let status: RecoJobStatus;
      try {
        status = initial ?? await getRecoJob(jobId);
        initial = undefined;
      } catch (error) {
        if (tracking.current !== token) return;
        if (isMissingJob(error)) {
          await finishMissingJob();
          return;
        }
        if (mounted.current) {
          setRunning({ jobId, statusUnavailable: true, statusLine: "The job may still be running. Retry to check its status." });
        } else if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
          return;
        }
        await sleep(3000);
        continue;
      }
      if (tracking.current !== token) return;
      const statusLine = status.lastMessage || status.message || "Running reconciliation...";
      if (status.status === "running" || status.status === "stopping") {
        if (mounted.current) {
          setRunning({ jobId, statusLine, logLines: status.messages, progress: status.progress, isStopping: status.status === "stopping" });
          args.postStatus("CONSO_PROGRESS", statusLine);
        }
        await sleep(900);
        continue;
      }
      if (status.status === "awaiting_input" || status.data?.status === "awaiting_input") {
        if (!mounted.current) return;
        setRunning(null);
        args.postStatus("CONSO_PROGRESS", statusLine);
        const review = status.data?.data?.reviewState ?? {};
        const plan = (review.missing_period_plan ?? {}) as { payload?: ConsoMissingPayload };
        setMissing({ jobId, payload: plan.payload ?? {}, message: status.data?.message || status.message || "Some selected periods are missing return data." });
        return;
      }
      // The run still owns its temporary inputs if the user leaves the page.
      await finishSources();
      if (!mounted.current || tracking.current !== token) return;
      setRunning(null);
      if (status.status === "stopped") {
        args.postStatus("CONSO_PROGRESS", "Reconciliation stopped.");
        return;
      }
      if (status.status === "done" && status.data?.status === "success") {
        args.postStatus("CONSO_PROGRESS", statusLine);
        setResult(makeRecoCompletion(status, status.data));
        const output = status.data.data?.outputPath;
        if (output) void openRecoPath(output, args.baseDir, { selectFile: true }).catch(() => undefined);
        return;
      }
      const message = status.errors[0] || status.data?.message || status.message || "Reconciliation failed.";
      setError(message);
      args.postStatus("GENERAL_ERROR", message);
      return;
    }
  }, [args, finishMissingJob, finishSources]);

  const launch = useCallback(async (allowMissingPeriods = false, existingId?: string) => {
    if (!mounted.current || commandPending.current || running) return;
    setError("");
    setResult(null);
    const token = ++tracking.current;
    if (existingId) return track(existingId, token);
    commandPending.current = true;
    setStarting(true);
    let job: RecoJobStatus;
    try {
      job = await startRecoJob({
        recoKind: args.kind,
        baseDir: args.baseDir,
        gstinFolder: args.selectedClient.gstinFolder,
        fy: "",
        periods: args.periods,
        gstr1Paths: args.sourcePaths.gstr1,
        gstr1PdfPaths: args.sourcePaths.gstr1Pdf,
        gstr2bPaths: args.sourcePaths.gstr2b,
        gstr3bPaths: args.sourcePaths.gstr3b,
        allowMissingPeriods,
      });
    } finally {
      commandPending.current = false;
      if (mounted.current) setStarting(false);
    }
    if (tracking.current === token) await track(job.jobId, token, job);
  }, [args, running, track]);

  const stop = async () => {
    if (!running || running.isStopping || commandPending.current) return;
    const { jobId } = running;
    const token = ++tracking.current;
    commandPending.current = true;
    setRunning({ ...running, isStopping: true, statusLine: "Requesting stop..." });
    let status: RecoJobStatus | undefined;
    try {
      status = await stopRecoJob(jobId);
    } catch (error) {
      if (isMissingJob(error)) {
        await finishMissingJob();
        return;
      }
    } finally {
      commandPending.current = false;
    }
    if (!status) {
      if (mounted.current) {
        setRunning({ jobId, statusUnavailable: true, statusLine: "Could not confirm the stop request. Check the run status or try stopping again." });
      }
      await sleep(3000);
    }
    if (tracking.current === token) await track(jobId, token, status);
  };

  useRemoteRecoRecovery(args.selectedClient.clientId, args.kind, (jobId) => launch(false, jobId), setError);
  useWaitingRecoRun(missing?.jobId ?? null, () => setMissing(null));

  const resumeMissing = async (proceed: boolean) => {
    const next = missing && !isRemoteBrowser() ? await continueRecoReview(missing.jobId, {}, proceed, !proceed) : undefined;
    setMissing(null);
    await launch(proceed, next);
  };

  const handleMissingAction = useCallback(async (action: string) => {
    if (!missing) return;
    if (action === "cancel") { if (!isRemoteBrowser()) await stopRecoJob(missing.jobId); setMissing(null); return; }
    if (action === "proceed") { await resumeMissing(true); return; }
    const portal = await args.ensurePortalReady();
    if (portal.state !== "logged_in" || !portal.sessionId) throw new Error(portal.message || "GST portal login is required.");
    const labels = missing.payload;
    const wants = (label: keyof ConsoMissingPayload, specific: string) => action === "download_all" || action === specific ? labels[label] ?? [] : [];
    const gstr1 = wants("GSTR1 ZIP", "download_gstr1");
    const gstr1Pdf = wants("GSTR1 PDF", "download_gstr1_pdf");
    const gstr2b = wants("GSTR2B JSON", "download_2b");
    const gstr3b = wants("GSTR3B PDF", "download_3b_pdf");
    const periods = Array.from(new Set([...gstr1, ...gstr1Pdf, ...gstr2b, ...gstr3b])).sort();
    const job = await startDownloadsJob({
      sessionId: portal.sessionId,
      periods,
      browserDownloads: [...(gstr1Pdf.length ? [["GSTR1", "pdf"]] : []), ...(gstr3b.length ? [["GSTR3B", args.kind === "gstr1_vs_3b" ? "pdf" : "sysgen_pdf"]] : [])],
      apiReturnTypes: [...(gstr1.length ? ["GSTR1"] : []), ...(gstr2b.length ? ["GSTR2B"] : []), ...(gstr3b.length ? ["GSTR3B"] : [])],
      selectedItems: [], conflictAction: "skip", backgroundMode: "wait",
    });
    for (;;) {
      const status = await getDownloadsJob(job.jobId);
      args.postStatus("DOWNLOAD_PROGRESS", status.message || "Downloading missing returns...");
      if (status.status === "running" || status.status === "background") { await sleep(1000); continue; }
      if (status.status !== "done" && !(status.indexError && status.errors.length === 1 && status.filesDownloaded > 0)) throw new Error(status.errors[0] || status.message || "Missing return download failed.");
      break;
    }
    // The next backend prepare validates saved originals, including index-failure recovery.
    await resumeMissing(false);
  }, [args, missing, resumeMissing]);

  return {
    running, starting, missing, result, error, setError,
    launch: () => launch(false),
    handleMissingAction,
    stop,
    retryStatus: () => { if (running?.statusUnavailable && !commandPending.current) void track(running.jobId, ++tracking.current); },
    rerunAfterImport: () => resumeMissing(false),
  };
}
