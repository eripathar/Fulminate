import { useCallback, useState } from "react";
import dayjs from "dayjs";
import type { AppStatusCategory } from "../../app/status/AppStatusContext";
import type { PortalStatus, SelectedClient } from "../clients/records";
import { getPdfMerge, startPdfMerge, submitPdfMergeAction, type PdfMergeJob } from "./pdfMergeApi";

type UseDashboardPdfMergeArgs = {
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

export function useDashboardPdfMerge({
  selectedClient,
  defaultDownloadDir,
  fromMonth,
  toMonth,
  ensurePortalReady,
  pushStatus,
}: UseDashboardPdfMergeArgs) {
  const [job, setJob] = useState<PdfMergeJob | null>(null);

  const poll = useCallback(async (jobId: string) => {
    while (true) {
      const next = await getPdfMerge(jobId);
      setJob(next);
      if (next.message) {
        pushStatus(next.status === "error" ? "GENERAL_ERROR" : "CONSO_PROGRESS", next.message);
      }
      if (next.status !== "running") {
        return next;
      }
      await sleep(1000);
    }
  }, [pushStatus]);

  const launchPdfMerge = useCallback(async (key: "gstr1" | "gstr3b") => {
    if (!selectedClient?.gstinFolder) {
      throw new Error("This client does not have a detected GSTIN folder in Downloads.");
    }
    const periods = buildPeriods(fromMonth, toMonth);
    if (!periods.length) {
      throw new Error("Select a valid topbar month range first.");
    }
    const label = key === "gstr1" ? "GSTR1" : "GSTR3B";
    pushStatus("CONSO_PROGRESS", `Starting ${label} PDF merge...`);
    const started = await startPdfMerge({
      baseDir: defaultDownloadDir,
      gstinFolder: selectedClient.gstinFolder,
      periods,
      returnType: label,
      sessionId: selectedClient.sessionId ?? "",
    });
    setJob(started);
    return poll(started.jobId);
  }, [defaultDownloadDir, fromMonth, poll, pushStatus, selectedClient, toMonth]);

  const handleMissingAction = useCallback(async (action: string) => {
    if (!job) {
      return;
    }
    let sessionId = "";
    if (action !== "proceed" && action !== "cancel") {
      const portal = await ensurePortalReady();
      if (portal.state !== "logged_in" || !portal.sessionId) {
        throw new Error(portal.message || "Portal login is required to download missing PDFs.");
      }
      sessionId = portal.sessionId;
    }
    const updated = await submitPdfMergeAction(job.jobId, action, sessionId);
    setJob(updated);
    if (action === "cancel") {
      setJob(null);
      return;
    }
    return poll(job.jobId);
  }, [ensurePortalReady, job, poll]);

  const closeJob = useCallback(() => setJob(null), []);

  return {
    job,
    launchPdfMerge,
    handleMissingAction,
    closeJob,
  };
}
