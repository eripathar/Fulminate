import { useCallback, useRef, useState } from "react";
import { getLedgerExportJob, startLedgerExportJob } from "./api";
import { getConsoJob, startConsoJob, submitConsoMissingAction } from "../overview/consoApi";
import type { SelectedClient } from "../clients/records";
import type { PortalStatus } from "../clients/records";
import type { AppStatusCategory } from "../../app/status/AppStatusContext";
import type { ConsoJobStatus } from "../overview/consoRecords";
import type { DownloadsExportPlan } from "./useDownloadsExportPlan";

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
  results: QueueResultItem[];
  isBusy: boolean;
  stoppedEarly: boolean;
};

type ErrorDecisionPrompt = {
  label: string;
  message: string;
};

type UseDownloadsExportQueueArgs = {
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  plan: DownloadsExportPlan;
  validate: boolean;
  ensurePortalReady: () => Promise<PortalStatus>;
  onStatusEvent?: (category: AppStatusCategory, message: string) => void;
  onRefresh: () => Promise<void>;
};

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function statusCategoryForMessage(message: string): AppStatusCategory {
  return /download/i.test(message) ? "DOWNLOAD_PROGRESS" : "CONSO_PROGRESS";
}

function buildInitialModalState(totalJobs: number): QueueModalState {
  return {
    completedJobs: 0,
    totalJobs,
    currentLabel: "",
    currentMessage: "",
    results: [],
    isBusy: false,
    stoppedEarly: false,
  };
}

export function useDownloadsExportQueue({
  selectedClient,
  defaultDownloadDir,
  plan,
  validate,
  ensurePortalReady,
  onStatusEvent,
  onRefresh,
}: UseDownloadsExportQueueArgs) {
  const [modalState, setModalState] = useState<QueueModalState>(() => buildInitialModalState(plan.totalJobs));
  const [activeConsoJob, setActiveConsoJob] = useState<ConsoJobStatus | null>(null);
  const [decisionPrompt, setDecisionPrompt] = useState<ErrorDecisionPrompt | null>(null);
  const [missingActionBusy, setMissingActionBusy] = useState(false);
  const [loginPrompt, setLoginPrompt] = useState<string | null>(null);
  const [loginBusy, setLoginBusy] = useState(false);
  const missingResumeRef = useRef<((job: ConsoJobStatus) => void) | null>(null);
  const decisionResumeRef = useRef<((choice: "continue" | "stop") => void) | null>(null);
  const loginResumeRef = useRef<((choice: "login" | "cancel") => void) | null>(null);

  const pushStatus = useCallback((category: AppStatusCategory, message: string) => {
    onStatusEvent?.(category, message);
  }, [onStatusEvent]);

  const appendResult = useCallback((result: QueueResultItem) => {
    setModalState((current) => ({
      ...current,
      results: [...current.results, result],
      completedJobs: current.completedJobs + (result.status === "stopped" ? 0 : 1),
    }));
  }, []);

  const updateCurrent = useCallback((currentLabel: string, currentMessage: string) => {
    setModalState((current) => ({
      ...current,
      currentLabel,
      currentMessage,
      isBusy: true,
    }));
  }, []);

  const askErrorDecision = useCallback((label: string, message: string) => (
    new Promise<"continue" | "stop">((resolve) => {
      decisionResumeRef.current = resolve;
      setDecisionPrompt({ label, message });
    })
  ), []);

  const waitForMissingResolution = useCallback((job: ConsoJobStatus) => (
    new Promise<ConsoJobStatus>((resolve) => {
      missingResumeRef.current = resolve;
      setActiveConsoJob(job);
    })
  ), []);

  const askForLogin = useCallback((message: string) => (
    new Promise<"login" | "cancel">((resolve) => {
      loginResumeRef.current = resolve;
      setLoginPrompt(message);
    })
  ), []);

  const closeSummary = useCallback(() => {
    setModalState(buildInitialModalState(plan.totalJobs));
    setDecisionPrompt(null);
    setLoginPrompt(null);
    setActiveConsoJob(null);
  }, [plan.totalJobs]);

  const handleDecision = useCallback((choice: "continue" | "stop") => {
    setDecisionPrompt(null);
    decisionResumeRef.current?.(choice);
    decisionResumeRef.current = null;
  }, []);

  const handleLoginChoice = useCallback(async (choice: "login" | "cancel") => {
    if (choice === "cancel") {
      setLoginPrompt(null);
      loginResumeRef.current?.("cancel");
      loginResumeRef.current = null;
      return;
    }

    setLoginBusy(true);
    try {
      const portal = await ensurePortalReady();
      if (portal.state !== "logged_in" || !portal.sessionId) {
        throw new Error(portal.message || "Portal login is required to download missing returns.");
      }
      setLoginPrompt(null);
      loginResumeRef.current?.("login");
      loginResumeRef.current = null;
    } catch (error) {
      pushStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Portal login failed.");
    } finally {
      setLoginBusy(false);
    }
  }, [ensurePortalReady, pushStatus]);

  const handleMissingAction = useCallback(async (action: string) => {
    if (!activeConsoJob) {
      return;
    }
    setMissingActionBusy(true);
    try {
      let sessionId = "";
      if (action !== "proceed" && action !== "cancel") {
        if (!selectedClient.sessionId) {
          const loginChoice = await askForLogin("Portal login is required to download missing returns.");
          if (loginChoice === "cancel") {
            return;
          }
        }
        const portal = await ensurePortalReady();
        if (portal.state !== "logged_in" || !portal.sessionId) {
          throw new Error(portal.message || "Portal login is required to download missing returns.");
        }
        sessionId = portal.sessionId;
      }
      const updated = await submitConsoMissingAction(activeConsoJob.jobId, action, sessionId);
      setActiveConsoJob(updated.status === "awaiting_input" ? updated : null);
      if (updated.lastMessage) {
        pushStatus(statusCategoryForMessage(updated.lastMessage), updated.lastMessage);
      }
      missingResumeRef.current?.(updated);
      missingResumeRef.current = null;
    } catch (error) {
      const message = error instanceof Error ? error.message : "Missing returns action failed.";
      if (/not waiting for input/i.test(message)) {
        try {
          const latest = await getConsoJob(activeConsoJob.jobId);
          setActiveConsoJob(latest.status === "awaiting_input" ? latest : null);
          if (latest.lastMessage) {
            pushStatus(statusCategoryForMessage(latest.lastMessage), latest.lastMessage);
          }
          if (latest.status !== "awaiting_input") {
            missingResumeRef.current?.(latest);
            missingResumeRef.current = null;
            return;
          }
        } catch (refreshError) {
          const refreshMessage = refreshError instanceof Error ? refreshError.message : message;
          pushStatus("GENERAL_ERROR", refreshMessage);
          return;
        }
      }
      pushStatus("GENERAL_ERROR", message);
    } finally {
      setMissingActionBusy(false);
    }
  }, [activeConsoJob, askForLogin, ensurePortalReady, pushStatus, selectedClient.sessionId]);

  const runConsoJob = useCallback(async (
    job: DownloadsExportPlan["consoJobs"][number],
    jobIndex: number,
  ): Promise<"continue" | "stop"> => {
    const jobLabel = `${job.label} export`;
    updateCurrent(jobLabel, `Starting ${job.label} export...`);
    pushStatus("CONSO_PROGRESS", `Starting ${job.label} export...`);

    let current = await startConsoJob({
      baseDir: defaultDownloadDir,
      gstinFolder: selectedClient.gstinFolder,
      periods: job.periods,
      returnType: job.key,
      validate: job.supportsValidation ? validate : false,
      sessionId: selectedClient.sessionId ?? "",
    });
    setActiveConsoJob(current);

    while (true) {
      const statusMessage = current.lastMessage || current.message || `Running ${job.label} export...`;
      updateCurrent(jobLabel, statusMessage);
      if (current.lastMessage) {
        pushStatus(statusCategoryForMessage(current.lastMessage), current.lastMessage);
      }

      if (current.status === "awaiting_input" && current.missingPayload) {
        current = await waitForMissingResolution(current);
        continue;
      }

      if (current.status === "done") {
        appendResult({
          key: `${job.key}-${jobIndex}`,
          label: jobLabel,
          status: current.result?.cancelled ? "cancelled" : "done",
          message: current.result?.message || statusMessage,
          outputPath: current.result?.outputPath || undefined,
          validationMessage: current.result?.validationMessage || undefined,
          errors: current.errors,
        });
        setActiveConsoJob(null);
        return "continue";
      }

      if (current.status === "error") {
        appendResult({
          key: `${job.key}-${jobIndex}`,
          label: jobLabel,
          status: "error",
          message: current.errors[0] || statusMessage,
          outputPath: current.result?.outputPath || undefined,
          validationMessage: current.result?.validationMessage || undefined,
          errors: current.errors,
        });
        setActiveConsoJob(null);
        const decision = await askErrorDecision(jobLabel, current.errors[0] || statusMessage);
        return decision;
      }

      await sleep(1200);
      current = await getConsoJob(current.jobId);
      setActiveConsoJob(current);
    }
  }, [
    appendResult,
    askErrorDecision,
    defaultDownloadDir,
    pushStatus,
    selectedClient.gstinFolder,
    selectedClient.sessionId,
    updateCurrent,
    validate,
    waitForMissingResolution,
  ]);

  const runLedgerJob = useCallback(async (
    job: DownloadsExportPlan["ledgerJobs"][number],
    jobIndex: number,
  ): Promise<"continue" | "stop"> => {
    const jobLabel = `${job.label} export`;
    updateCurrent(jobLabel, `Starting ${job.label} export...`);
    pushStatus("CONSO_PROGRESS", `Starting ${job.label} export...`);

    let current = await startLedgerExportJob({
      baseDir: defaultDownloadDir,
      gstinFolder: selectedClient.gstinFolder,
      ledgerKind: job.key,
      periods: job.periods,
    });

    while (current.status === "running") {
      updateCurrent(jobLabel, current.message || `Running ${job.label} export...`);
      await sleep(1000);
      current = await getLedgerExportJob(current.jobId);
    }

    if (current.status === "done") {
      appendResult({
        key: `${job.key}-${jobIndex}`,
        label: jobLabel,
        status: "done",
        message: current.message || `${job.label} export completed.`,
        outputPath: current.outputPath,
        errors: current.errors,
      });
      return "continue";
    }

    appendResult({
      key: `${job.key}-${jobIndex}`,
      label: jobLabel,
      status: "error",
      message: current.errors[0] || current.message || `${job.label} export failed.`,
      outputPath: current.outputPath,
      errors: current.errors,
    });
    return askErrorDecision(jobLabel, current.errors[0] || current.message || `${job.label} export failed.`);
  }, [appendResult, askErrorDecision, defaultDownloadDir, pushStatus, selectedClient.gstinFolder, updateCurrent]);

  const startExport = useCallback(async () => {
    if (!plan.totalJobs) {
      return;
    }
    if (!selectedClient.gstinFolder) {
      throw new Error("This client does not have a detected GSTIN folder in Downloads.");
    }
    if (!defaultDownloadDir) {
      throw new Error("Download directory is not ready yet.");
    }

    setModalState({
      completedJobs: 0,
      totalJobs: plan.totalJobs,
      currentLabel: "",
      currentMessage: "Preparing export queue...",
      results: [],
      isBusy: true,
      stoppedEarly: false,
    });
    setDecisionPrompt(null);
    setActiveConsoJob(null);

    let shouldRefresh = false;
    let stoppedEarly = false;
    try {
      for (let index = 0; index < plan.jobs.length; index += 1) {
        const job = plan.jobs[index];
        const outcome = job.kind === "conso"
          ? await runConsoJob(job, index)
          : await runLedgerJob(job, index);
        shouldRefresh = true;
        if (outcome === "stop") {
          stoppedEarly = true;
          break;
        }
      }
    } finally {
      setActiveConsoJob(null);
      if (shouldRefresh) {
        await onRefresh().catch(() => undefined);
      }
      setModalState((current) => ({
        ...current,
        isBusy: false,
        currentLabel: stoppedEarly ? "Export stopped" : "Export complete",
        currentMessage: stoppedEarly ? "The export queue was stopped before finishing all jobs." : "All selected exports have finished.",
        stoppedEarly,
      }));
    }
  }, [defaultDownloadDir, onRefresh, plan, runConsoJob, runLedgerJob, selectedClient.gstinFolder]);

  return {
    modalState,
    activeConsoJob,
    decisionPrompt,
    loginPrompt,
    loginBusy,
    missingActionBusy,
    startExport,
    closeSummary,
    handleDecision,
    handleLoginChoice,
    handleMissingAction,
  };
}
