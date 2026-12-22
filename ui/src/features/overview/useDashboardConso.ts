import { useCallback, useEffect, useRef, useState } from "react";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { ApiError, requestJson } from "../../api/client";
import dayjs from "dayjs";
import { createGstr2bHsnCopy, getActiveConsoJob, getConsoJob, startConsoJob, submitConsoMissingAction } from "./consoApi";
import { openOutputFolder, openOutputPath } from "../../shared/openOutputPath";
import type { ConsoJobStatus, ConsoReturnType, ConsoSourceOverrides } from "./consoRecords";
import type { SelectedClient } from "../clients/records";
import type { PortalStatus } from "../clients/records";
import type { AppStatusCategory } from "../../app/status/AppStatusContext";

type UseDashboardConsoArgs = {
  selectedClient: SelectedClient | null;
  defaultDownloadDir: string;
  fromMonth: string;
  toMonth: string;
  ensurePortalReady: () => Promise<PortalStatus>;
  pushStatus: (category: AppStatusCategory, message: string) => void;
};

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function buildPeriods(fromMonth: string, toMonth: string): string[] {
  let cursor = dayjs(`${fromMonth}-01`);
  const end = dayjs(`${toMonth}-01`);
  const periods: string[] = [];
  while (cursor.isBefore(end) || cursor.isSame(end, "month")) {
    periods.push(cursor.format("MMYYYY"));
    cursor = cursor.add(1, "month");
  }
  return periods;
}

function statusCategoryForMessage(message: string): AppStatusCategory {
  return /download/i.test(message) ? "DOWNLOAD_PROGRESS" : "CONSO_PROGRESS";
}

function toReturnType(key: "gstr1" | "gstr2b" | "gstr3b"): ConsoReturnType {
  if (key === "gstr1") return "GSTR1";
  if (key === "gstr2b") return "GSTR2B";
  return "GSTR3B";
}

export function useDashboardConso({
  selectedClient,
  defaultDownloadDir,
  fromMonth,
  toMonth,
  ensurePortalReady,
  pushStatus,
}: UseDashboardConsoArgs) {
  const [job, setJob] = useState<ConsoJobStatus | null>(null);
  const [isLaunching, setIsLaunching] = useState(false);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [failureMessage, setFailureMessage] = useState("");
  const launchInFlightRef = useRef(false);
  const currentClientId = useRef(selectedClient?.clientId);
  currentClientId.current = selectedClient?.clientId;

  const failConso = useCallback((error: unknown) => {
    const message = error instanceof Error ? error.message : "Consolidation could not complete.";
    setFailureMessage(message);
    pushStatus("GENERAL_ERROR", message);
  }, [pushStatus]);

  const pollJob = useCallback(async (jobId: string, disconnected: () => boolean = () => false) => {
    const clientId = currentClientId.current;
    while (true) {
      const next = await getConsoJob(jobId);
      if (disconnected() || clientId !== currentClientId.current) return next;
      setJob(next);
      if (next.lastMessage) {
        pushStatus(statusCategoryForMessage(next.lastMessage), next.lastMessage);
      }
      if (next.status === "awaiting_input" || next.status === "done" || next.status === "error") {
        if (next.result?.folderOpenError) {
          pushStatus("FOLDER_OPEN", `Folder open failed: ${next.result.folderOpenError}`);
        }
        if (next.status === "error") {
          pushStatus("GENERAL_ERROR", "Consolidation could not complete. Check the selected inputs and try again.");
        }
        return next;
      }
      await sleep(1200);
    }
  }, [pushStatus]);

  const recoveryCallbacks = useRef({ pollJob, pushStatus });
  recoveryCallbacks.current = { pollJob, pushStatus };

  useEffect(() => {
    setJob(null);
    setFailureMessage("");
    if (!selectedClient?.clientId) return;
    let disposed = false;
    const clientId = selectedClient.clientId;
    const lookup = isRemoteBrowser()
      ? requestJson<{ jobs: { job_id: string; client_id: string; kind: string; status: string }[] }>("/api/remote/operations")
        .then(({ jobs }) => jobs.find((item) => item.client_id === clientId && item.kind === "conso" && ["running", "awaiting_input"].includes(item.status))?.job_id)
      : getActiveConsoJob(clientId).then((active) => active?.jobId);
    void lookup.then((jobId) => {
      if (jobId && !disposed) return recoveryCallbacks.current.pollJob(jobId, () => disposed);
    }).catch(() => { if (!disposed) recoveryCallbacks.current.pushStatus("GENERAL_ERROR", "Could not restore the running consolidation. Check Activity before starting again."); });
    return () => { disposed = true; };
  }, [selectedClient?.clientId]);

  useEffect(() => {
    if (!job || !["awaiting_input", "stopping"].includes(job.status) || isRemoteBrowser()) return;
    let disposed = false;
    const timer = window.setInterval(() => {
      void getConsoJob(job.jobId).then((next) => {
        if (!disposed) setJob((current) => current?.jobId === job.jobId && ["awaiting_input", "stopping"].includes(current.status) ? next : current);
      }).catch(() => undefined);
    }, 1200);
    return () => { disposed = true; window.clearInterval(timer); };
  }, [job?.jobId, job?.status]);

  const launchConso = useCallback(async (
    key: "gstr1" | "gstr2b" | "gstr3b",
    validate: boolean,
    periodOverride?: { fromMonth: string; toMonth: string },
    sourceOverrides?: ConsoSourceOverrides,
  ) => {
    if (launchInFlightRef.current) {
      throw new Error("A consolidation is already starting.");
    }
    if (!selectedClient?.gstinFolder) {
      throw new Error("This client does not have a detected GSTIN folder in Downloads.");
    }

    const periods = buildPeriods(
      periodOverride?.fromMonth ?? fromMonth,
      periodOverride?.toMonth ?? toMonth,
    );
    if (!periods.length) {
      throw new Error("Select a valid topbar month range first.");
    }

    const launchStartedAt = Date.now();
    launchInFlightRef.current = true;
    setFailureMessage("");
    setStartedAt(launchStartedAt);
    setIsLaunching(true);
    pushStatus("CONSO_PROGRESS", `Starting ${toReturnType(key)} Conso...`);
    try {
      const started = await startConsoJob({
        baseDir: defaultDownloadDir,
        gstinFolder: selectedClient.gstinFolder,
        periods,
        returnType: toReturnType(key),
        validate,
        sessionId: selectedClient.sessionId ?? "",
        ...sourceOverrides,
      });
      setJob(started);
      return await pollJob(started.jobId);
    } catch (error) {
      if (!isRemoteBrowser() && error instanceof ApiError && error.status === 409 && selectedClient.clientId) {
        const existing = await getActiveConsoJob(selectedClient.clientId).catch(() => null);
        if (existing) return await pollJob(existing.jobId);
      }
      failConso(error);
      throw error;
    } finally {
      launchInFlightRef.current = false;
      setIsLaunching(false);
    }
  }, [defaultDownloadDir, failConso, fromMonth, pollJob, pushStatus, selectedClient?.clientId, selectedClient?.gstinFolder, selectedClient?.sessionId, toMonth]);

  const submitMissingAction = useCallback(async (action: string) => {
    if (!job) {
      return;
    }
    let sessionId = "";
    if (action.startsWith("download_")) {
      const portal = await ensurePortalReady();
      if (portal.state !== "logged_in" || !portal.sessionId) {
        throw new Error(portal.message || "Portal login is required to download missing returns.");
      }
      sessionId = portal.sessionId;
    }
    try {
      const updated = await submitConsoMissingAction(job.jobId, action, sessionId);
      if (action === "cancel") {
        setJob(updated);
        pushStatus("CONSO_PROGRESS", "Conso request cancelled.");
        return updated;
      }
      setJob(updated);
      return await pollJob(job.jobId);
    } catch (error) {
      const current = await getConsoJob(job.jobId).catch(() => null);
      if (current) setJob(current);
      throw error;
    }
  }, [ensurePortalReady, job, pollJob, pushStatus]);

  const launchGstr2bHsnConso = useCallback(async () => {
    const completed = await launchConso("gstr2b", true);
    const sourcePath = completed.result?.outputPath ?? "";
    if (!sourcePath || completed.result?.cancelled || completed.result?.returnType !== "GSTR2B") {
      return completed;
    }
    pushStatus("CONSO_PROGRESS", "Adding empty HSN / SAC column to GSTR 2B Conso...");
    const copied = await createGstr2bHsnCopy({
      baseDir: defaultDownloadDir,
      sourcePath,
    });
    const updated: ConsoJobStatus = {
      ...completed,
      lastMessage: copied.message,
      messages: [...completed.messages, copied.message],
      result: completed.result
        ? {
            ...completed.result,
            outputPath: copied.outputPath,
            message: copied.message,
            folderOpenError: copied.folderOpenError,
          }
        : completed.result,
    };
    setJob(updated);
    pushStatus("CONSO_PROGRESS", copied.message);
    return updated;
  }, [defaultDownloadDir, launchConso, pushStatus]);

  const closeJob = useCallback(() => {
    setJob(null);
    setFailureMessage("");
    setStartedAt(null);
  }, []);

  const openResultFolder = useCallback(async () => {
    const outputPath = job?.result?.outputPath ?? "";
    if (!outputPath) {
      throw new Error("Conso output folder is not available.");
    }
    await openOutputFolder(outputPath, defaultDownloadDir);
  }, [defaultDownloadDir, job?.result?.outputPath]);

  const openResultFile = useCallback(async () => {
    const outputPath = job?.result?.outputPath ?? "";
    if (!outputPath) {
      throw new Error("Conso output file is not available.");
    }
    await openOutputPath(outputPath, defaultDownloadDir);
  }, [defaultDownloadDir, job?.result?.outputPath]);

  return {
    job,
    isLaunching,
    isBusy: isLaunching || job?.status === "running" || job?.status === "stopping" || job?.status === "awaiting_input",
    startedAt,
    failureMessage,
    launchConso,
    launchGstr2bHsnConso,
    submitMissingAction,
    openResultFile,
    openResultFolder,
    closeJob,
  };
}
