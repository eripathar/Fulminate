import { useCallback, useState } from "react";
import dayjs from "dayjs";
import { getDownloadsJob, startDownloadsJob, triggerDownloadsSync } from "../downloads/api";
import { continueRecoReview, getRecoJob, openRecoPath, startRecoJob, stopRecoJob } from "../reconciliation/api";
import { useWaitingRecoRun } from "../../api/useRemoteRecoRecovery";
import { isRemoteBrowser } from "../../api/runtimeMode";
import type { ConsoMissingPayload } from "./consoRecords";
import type { SelectedClient, PortalStatus } from "../clients/records";
import type { AppStatusCategory } from "../../app/status/AppStatusContext";

type QueueResultItem = {
  key: string;
  label: string;
  status: "done" | "error" | "cancelled" | "stopped";
  message: string;
  outputPath?: string;
  validationMessage?: string;
  errors: string[];
};

type QueueModalState = {
  completedJobs: number;
  totalJobs: number;
  currentLabel: string;
  currentMessage: string;
  progress?: import("../../shared/workflowProgress").WorkflowProgress | null;
  logLines?: string[];
  results: QueueResultItem[];
  isBusy: boolean;
  stoppedEarly: boolean;
};

type MissingState = {
  jobId: string;
  availablePeriods: string[];
  requestedPeriods: string[];
  payload: ConsoMissingPayload;
  message: string;
} | null;

type UseDashboardGstr1Vs3bRecoArgs = {
  selectedClient: SelectedClient | null;
  defaultDownloadDir: string;
  fromMonth: string;
  toMonth: string;
  ensurePortalReady: () => Promise<PortalStatus>;
  pushStatus: (category: AppStatusCategory, message: string) => void;
};

function buildInitialModalState(): QueueModalState {
  return {
    completedJobs: 0,
    totalJobs: 1,
    currentLabel: "",
    currentMessage: "",
    results: [],
    isBusy: false,
    stoppedEarly: false,
  };
}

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

export function useDashboardGstr1Vs3bReco({
  selectedClient,
  defaultDownloadDir,
  fromMonth,
  toMonth,
  ensurePortalReady,
  pushStatus,
}: UseDashboardGstr1Vs3bRecoArgs) {
  const [modalState, setModalState] = useState<QueueModalState>(() => buildInitialModalState());
  const [missingState, setMissingState] = useState<MissingState>(null);
  useWaitingRecoRun(missingState?.jobId ?? null, () => setMissingState(null));

  const closeSummary = useCallback(() => {
    setModalState(buildInitialModalState());
  }, []);

  const runReco = useCallback(async (periods: string[], allowMissingPeriods = false, existingId?: string) => {
    if (!selectedClient?.gstinFolder) {
      throw new Error("Select a client first.");
    }
    const label = "GSTR1 vs 3B export";
    setModalState({
      completedJobs: 0,
      totalJobs: 1,
      currentLabel: label,
      currentMessage: "Starting GSTR1 vs 3B reconciliation...",
      results: [],
      isBusy: true,
      stoppedEarly: false,
    });
    pushStatus("CONSO_PROGRESS", "Starting GSTR1 vs 3B reconciliation...");

    try {
      const fy = periods[0] ? `${periods[0].slice(2, 6)}-${String(Number(periods[0].slice(2, 6)) + 1).slice(2)}` : "";
      const job = existingId ? { jobId: existingId } : await startRecoJob({
        recoKind: "gstr1_vs_3b",
        baseDir: defaultDownloadDir,
        gstinFolder: selectedClient.gstinFolder,
        fy,
        periods,
        allowMissingPeriods,
      });

      for (;;) {
        const status = await getRecoJob(job.jobId);
        const statusLine = status.lastMessage || status.message || "Running GSTR1 vs 3B reconciliation...";
        setModalState((current) => ({
          ...current,
          currentLabel: label,
          currentMessage: statusLine,
          progress: status.progress,
          logLines: status.messages,
          isBusy: status.status === "running" || status.status === "stopping",
        }));
        pushStatus("CONSO_PROGRESS", statusLine);

        if (status.status === "running" || status.status === "stopping") {
          await sleep(900);
          continue;
        }

        if (status.status === "stopped") { closeSummary(); return; }
        if (status.status === "awaiting_input") {
          const plan = status.data?.data?.reviewState?.missing_period_plan as { payload?: ConsoMissingPayload; available_periods?: string[] } | undefined;
          setMissingState({ jobId: job.jobId, availablePeriods: plan?.available_periods ?? [],
            requestedPeriods: status.data?.data?.periods ?? periods, payload: plan?.payload ?? {}, message: status.data?.message || status.message });
          closeSummary();
          return;
        }

        if (status.status === "done" && status.data?.status === "success") {
          const outputPath = status.data.data?.outputPath;
          if (outputPath) void openRecoPath(outputPath, defaultDownloadDir, { selectFile: true }).catch(() => undefined);
          setModalState({
            completedJobs: 1,
            totalJobs: 1,
            currentLabel: "Export complete",
            currentMessage: status.data.message || "GSTR1 vs 3B reconciliation complete.",
            results: [{
              key: "gstr1_vs_3b",
              label,
              status: "done",
              message: status.data.message || "GSTR1 vs 3B reconciliation complete.",
              outputPath: status.data.data?.outputPath ?? undefined,
              errors: status.errors,
            }],
            isBusy: false,
            stoppedEarly: false,
          });
          return;
        }

        const message = status.errors[0] || status.data?.message || "GSTR1 vs 3B reconciliation failed.";
        setModalState({
          completedJobs: 0,
          totalJobs: 1,
          currentLabel: "Export failed",
          currentMessage: message,
          results: [{
            key: "gstr1_vs_3b",
            label,
            status: "error",
            message,
            errors: status.errors.length ? status.errors : [message],
          }],
          isBusy: false,
          stoppedEarly: false,
        });
        pushStatus("GENERAL_ERROR", message);
        return;
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : "GSTR1 vs 3B reconciliation failed.";
      setModalState({
        completedJobs: 0,
        totalJobs: 1,
        currentLabel: "Export failed",
        currentMessage: message,
        results: [{
          key: "gstr1_vs_3b",
          label: "GSTR1 vs 3B export",
          status: "error",
          message,
          errors: [message],
        }],
        isBusy: false,
        stoppedEarly: false,
      });
      pushStatus("GENERAL_ERROR", message);
    }
  }, [closeSummary, defaultDownloadDir, pushStatus, selectedClient?.gstinFolder]);

  const launchReco = useCallback(async () => {
    if (!selectedClient) {
      throw new Error("Select a client first.");
    }
    if (!defaultDownloadDir) {
      throw new Error("Download directory is not ready yet.");
    }
    if (!selectedClient.gstinFolder) {
      throw new Error("This client does not have a detected GSTIN folder in Downloads.");
    }

    const requestedPeriods = buildPeriods(fromMonth, toMonth);
    if (!requestedPeriods.length) {
      throw new Error("Select a valid topbar month range first.");
    }

    await runReco(requestedPeriods);
  }, [defaultDownloadDir, fromMonth, runReco, selectedClient, toMonth]);

  const advanceReview = useCallback(async (proceed: boolean) => {
    if (!missingState) return;
    const jobId = !isRemoteBrowser() ? await continueRecoReview(missingState.jobId, {}, proceed, !proceed) : undefined;
    setMissingState(null);
    await runReco(missingState.requestedPeriods, proceed, jobId);
  }, [missingState, runReco]);

  const handleMissingAction = useCallback(async (action: string) => {
    if (!missingState) {
      return;
    }
    if (action === "cancel") {
      if (!isRemoteBrowser()) await stopRecoJob(missingState.jobId);
      setMissingState(null);
      pushStatus("CONSO_PROGRESS", "GSTR1 vs 3B reconciliation cancelled.");
      return;
    }
    if (action === "proceed") {
      if (!missingState.availablePeriods.length) {
        throw new Error("No periods have both GSTR1 and GSTR3B PDFs available yet.");
      }
      await advanceReview(true);
      return;
    }

    const portal = await ensurePortalReady();
    if (portal.state !== "logged_in" || !portal.sessionId) {
      throw new Error(portal.message || "Portal login is required to download missing returns.");
    }

    const gstr1Periods = action === "download_all" || action === "download_gstr1_pdf"
      ? [...(missingState.payload["GSTR1 PDF"] ?? [])]
      : [];
    const gstr3bPeriods = action === "download_all" || action === "download_3b_pdf"
      ? [...(missingState.payload["GSTR3B PDF"] ?? [])]
      : [];
    const job = await startDownloadsJob({
      sessionId: portal.sessionId,
      periods: Array.from(new Set([...gstr1Periods, ...gstr3bPeriods])).sort(),
      browserDownloads: [...(gstr1Periods.length ? [["GSTR1", "pdf"]] : []), ...(gstr3bPeriods.length ? [["GSTR3B", "pdf"]] : [])],
      apiReturnTypes: [],
      selectedItems: [],
      conflictAction: "skip",
      backgroundMode: "wait",
    });

    setModalState({
      completedJobs: 0,
      totalJobs: 1,
      currentLabel: "Downloading missing returns",
      currentMessage: job.message || "Starting missing return download...",
      results: [],
      isBusy: true,
      stoppedEarly: false,
    });

    for (;;) {
      const status = await getDownloadsJob(job.jobId);
      setModalState((current) => ({
        ...current,
        currentLabel: "Downloading missing returns",
        currentMessage: status.message || "Downloading missing returns...",
        isBusy: status.status === "running",
      }));
      pushStatus("DOWNLOAD_PROGRESS", status.message || "Downloading missing returns...");
      if (status.status === "running") {
        await sleep(1000);
        continue;
      }
      if (status.status !== "done") {
        throw new Error(status.errors[0] || status.message || "Missing return download failed.");
      }
      break;
    }

    await triggerDownloadsSync({
      gstinFolder: selectedClient?.gstinFolder ?? "",
      gstin: selectedClient?.gstin ?? "",
    }).catch(() => undefined);
    await advanceReview(false);
  }, [advanceReview, ensurePortalReady, missingState, pushStatus, selectedClient]);

  const handleImportedReturns = useCallback(async () => {
    await advanceReview(false);
  }, [advanceReview]);

  return {
    modalState,
    missingState,
    closeSummary,
    handleMissingAction,
    handleImportedReturns,
    launchReco,
  };
}
