import { useCallback, useRef, useState } from "react";
import { pollSharedRecoJob, STARTING_RECONCILIATION } from "./pollSharedRecoJob";
import { useRemoteRecoRecovery, useWaitingRecoRun } from "../../../../api/useRemoteRecoRecovery";
import { isRemoteBrowser } from "../../../../api/runtimeMode";
import { continueRecoReview } from "../../api";
import { ApiError } from "../../../../api/client";
import type { SelectedClient } from "../../../clients/records";
import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import {
  getBooksRecoJob,
  getDownloadJob,
  openRecoPath,
  startBooksPrepareJob,
  startBooksRecoJob,
  startMissingPortalDownload,
  stopRecoJob as stopBooksRecoJob,
} from "../../booksRecoApi";
import {
  getPurchaseRecoJob,
  startPurchaseRecoPrepareJob,
  startMissing2BDownload,
  startPurchaseRecoJob,
  stopRecoJob as stopPurchaseRecoJob,
} from "../../purchaseRecoApi";
import { makeRecoCompletion, type RecoCompletion } from "../../recoCompletion";
import type { PurchaseReviewState } from "../../purchaseRecoRecords";
import type { RecoSettingsMap } from "../../recoSettingsRecords";
import { useSharedRecoSettings } from "./useSharedRecoSettings";
import { getFyFromPeriod } from "../purchase-reco/purchaseRecoPeriodRange";
import { useBooksRecoSourceInput } from "./useBooksRecoSourceInput";
import { usePurchaseColumnMapping } from "../purchase-reco/usePurchaseColumnMapping";
import { useRecoRunState } from "../../useRecoRunState";
import type { ReviewDraft } from "../purchase-reco/useRecoPrologueController";

type Args = {
  config: BooksRecoUiConfig;
  defaultDownloadDir: string;
  selectedClient: SelectedClient;
  pushStatus: (
    category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR",
    message: string,
  ) => void;
  selectedPeriodList: string[];
  currentMaxMonth: string;
  onPeriodRangeChange: (fromMonth: string, toMonth: string) => void;
  ensurePortalReady: () => Promise<{ state: string; sessionId?: string | null; message: string }>;
  gstr1Paths?: string[];
  gstr2bPaths?: string[];
  gstr3bPaths?: string[]; annual8aPaths?: string[];
  onTemporarySourcesFinished?: () => Promise<void>;
};

function normalizedMonthFromCompact(period: string): string {
  return `${period.slice(2, 6)}-${period.slice(0, 2)}`;
}

export function useSharedBooksRecoFlow({
  config,
  defaultDownloadDir,
  selectedClient,
  pushStatus,
  selectedPeriodList,
  currentMaxMonth,
  onPeriodRangeChange,
  ensurePortalReady,
  gstr1Paths = [],
  gstr2bPaths = [],
  gstr3bPaths = [], annual8aPaths = [],
  onTemporarySourcesFinished,
}: Args) {
  const [pageNote, setPageNote] = useState("");
  const { prologueState, setPrologueState, runningState, setRunningState, isStoppingReco, setIsStoppingReco,
    installReview, restoredPhases, startRunning, finishRunning } = useRecoRunState();
  const [reviewJobId, setReviewJobId] = useState<string | null>(null);
  const [successResult, setSuccessResult] = useState<RecoCompletion | null>(null);
  const activeRecoJobIdRef = useRef<string | null>(null);
  const activeRunTokenRef = useRef(0);
  const recoStartInFlightRef = useRef(false);
  const stopRequestedRef = useRef(false);
  const settings = useSharedRecoSettings({
    recoKind: config.recoKind,
    defaultDownloadDir,
    gstinFolder: selectedClient.gstinFolder,
  });

  const setup = settings.setup;

  const sourceInput = useBooksRecoSourceInput({
    config,
    defaultDownloadDir,
    selectedClient,
    selectedPeriodList,
    onPeriodRangeChange,
    setPageNote,
    pushStatus,
  });
  const { activeInputMode, purchaseFile, purchaseStatusText, sourceSummary, tallyState } = sourceInput;
  const mappingEnabled = config.recoKind === "purchase_vs_2b" && Boolean(purchaseFile?.storedPath && /\.(xlsx|csv)$/i.test(purchaseFile.fileName));
  const purchaseMapping = usePurchaseColumnMapping(purchaseFile?.storedPath, mappingEnabled);

  const pollRecoJob = useCallback(async (jobId: string, title: string, runToken: number, onSuccess?: "start-matching" | "hold-completion") => {
    return pollSharedRecoJob({ jobId, title, runToken, onSuccess, pageTitle: config.pageTitle,
      getJob: config.recoKind === "purchase_vs_2b" ? getPurchaseRecoJob : getBooksRecoJob,
      activeRunTokenRef, activeRecoJobIdRef, stopRequestedRef, setRunningState, setIsStoppingReco,
      setPageNote, pushStatus, onTemporarySourcesFinished });
  }, [config.pageTitle, config.recoKind, onTemporarySourcesFinished, pushStatus]);
  const trackJob = async (jobId: string, title: string, draft?: ReviewDraft) => {
    setSuccessResult(null);
    activeRecoJobIdRef.current = jobId;
    const status = await pollRecoJob(jobId, title, activeRunTokenRef.current);
    if (status?.status === "awaiting_input") {
      if (!isRemoteBrowser()) setReviewJobId(jobId);
      installReview((status.data?.data?.reviewState ?? {}) as PurchaseReviewState, draft);
    }
    else if (status?.status === "done" && status.data?.status === "success") {
      if (status.data.data?.outputPath || isRemoteBrowser()) setSuccessResult(makeRecoCompletion(status, status.data));
      else await trackJob(await continueRecoReview(jobId, {}), "Running reconciliation");
    }
    else if (status?.status === "error") settings.setPageError(status.errors[0] || config.runErrorText);
  };
  useRemoteRecoRecovery(selectedClient.clientId, config.recoKind, (jobId) => trackJob(jobId, "Restoring reconciliation"), settings.setPageError);
  useWaitingRecoRun(reviewJobId, () => { setReviewJobId(null); setPrologueState(null); void onTemporarySourcesFinished?.(); });

  const cancelReview = async () => {
    if (reviewJobId) await stopBooksRecoJob(reviewJobId).catch((error) => {
      if (!(error instanceof ApiError) || error.status !== 404) throw error;
    });
    setReviewJobId(null);
    setPrologueState(null);
    if (reviewJobId) await onTemporarySourcesFinished?.();
  };

  const continueReview = async (reviewState?: PurchaseReviewState, reprepare = false, draft?: ReviewDraft) => {
    if (!reviewJobId) return;
    const jobId = await continueRecoReview(reviewJobId, reviewState ?? {}, Boolean(reviewState?.allow_missing_periods), reprepare).catch((error) => {
      if (!(error instanceof ApiError) || ![404, 410].includes(error.status) || !reviewState) throw error;
      return null;
    });
    setReviewJobId(null);
    setPrologueState(null);
    await (jobId ? trackJob(jobId, "Running reconciliation", draft) : runReco(settings.readEffectiveSettings(), reviewState));
  };

  const handleStopReco = useCallback(async () => {
    const jobId = activeRecoJobIdRef.current;
    if (!jobId || stopRequestedRef.current) {
      return;
    }
    stopRequestedRef.current = true;
    setIsStoppingReco(true);
    settings.setPageError("");
    setRunningState((current) => current ? { ...current, statusLine: "Cancelling reco..." } : { title: "Running reconciliation", statusLine: "Cancelling reco..." });
    await (config.recoKind === "purchase_vs_2b" ? stopPurchaseRecoJob : stopBooksRecoJob)(jobId).catch(() => undefined);
  }, [config.recoKind, pushStatus, settings]);

  const runReco = useCallback(async (effectiveSettings: RecoSettingsMap, reviewState?: PurchaseReviewState, allowMissingPeriods = false) => {
    if (recoStartInFlightRef.current || activeRecoJobIdRef.current) {
      throw new Error("A reconciliation is already running.");
    }
    recoStartInFlightRef.current = true;
    const runToken = activeRunTokenRef.current + 1;
    activeRunTokenRef.current = runToken;
    if (!setup || !selectedClient.gstinFolder) {
      recoStartInFlightRef.current = false;
      throw new Error("Client folder not found for selected client.");
    }
    if (selectedPeriodList.length === 0) {
      recoStartInFlightRef.current = false;
      throw new Error("Please select at least one month.");
    }
    const usingTally = config.tallyEnabled && activeInputMode === "tally" && Boolean(tallyState.importRef);
    if (!usingTally && !purchaseMapping.canRun) {
      recoStartInFlightRef.current = false;
      throw new Error("Confirm the purchase column mapping before running.");
    }
    if (!usingTally && !(config.recoKind === "gstr8a_vs_2b" ? annual8aPaths.length : purchaseFile?.storedPath)) {
      recoStartInFlightRef.current = false;
      throw new Error(`Please select ${config.workbookLabel.toLowerCase()}.`);
    }
    setSuccessResult(null);
    const fy = getFyFromPeriod(selectedPeriodList[0]) || setup.defaultFy;
    const request = {
      recoKind: config.recoKind, baseDir: defaultDownloadDir, gstinFolder: selectedClient.gstinFolder, fy,
      periods: selectedPeriodList, purchaseRegisterPath: usingTally ? undefined : purchaseFile?.storedPath,
      purchaseImportRef: usingTally ? tallyState.importRef : undefined,
      purchaseSheetName: purchaseMapping.applied?.sheet_name, purchaseHeaderRow: purchaseMapping.applied?.header_row,
      purchaseColumnMapping: purchaseMapping.applied?.column_mapping,
      gstr1Paths, gstr2bPaths, gstr3bPaths, annual8aPaths, algoConfig: effectiveSettings,
    };
    const prepare = config.recoKind === "purchase_vs_2b" ? startPurchaseRecoPrepareJob : startBooksPrepareJob;
    stopRequestedRef.current = false;
    setIsStoppingReco(false);
    try {
      if (!reviewState) {
        startRunning("Preparing Reco", "Preparing reco...");
        const prepareJob = await prepare(request);
        if (activeRunTokenRef.current !== runToken) {
          return;
        }
        activeRecoJobIdRef.current = prepareJob.jobId;
        const prepareStatus = await pollRecoJob(prepareJob.jobId, "Preparing Reco", runToken, "start-matching");
        if (prepareStatus == null) {
          return;
        }
        if (prepareStatus.status === "awaiting_input") {
          if (!isRemoteBrowser()) setReviewJobId(prepareStatus.jobId);
          installReview((prepareStatus.data?.data?.reviewState ?? {}) as PurchaseReviewState);
          return;
        }
        if (prepareStatus.status === "stopped") {
          return;
        }
        if (!(prepareStatus.status === "done" && prepareStatus.data?.status === "success")) {
          throw new Error(prepareStatus.errors[0] || prepareStatus.data?.message || config.runErrorText);
        }
        if (!isRemoteBrowser()) { await trackJob(await continueRecoReview(prepareJob.jobId, {}), "Running reconciliation"); return; }
      }

      setPrologueState(null);
      setRunningState(STARTING_RECONCILIATION);
      let job;
      try {
        job = await (config.recoKind === "purchase_vs_2b" ? startPurchaseRecoJob : startBooksRecoJob)({
          ...request,
          reviewState,
          allowMissingPeriods,
        });
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          if (typeof error.detail === "object" && error.detail && "code" in error.detail && error.detail.code === "resource_busy") {
            throw new Error("A reconciliation is already running for this client. Wait for it to finish or stop it from Activity.");
          }
          throw new Error("Source changed; reprepare required. Your previous decisions were not applied.");
        }
        if (!(error instanceof ApiError) || error.status !== 410 || !reviewState) throw error;
        startRunning("Preparing Reco", "Review expired. Preparing it again...");
        const prepareJob = await prepare(request);
        activeRecoJobIdRef.current = prepareJob.jobId;
        const prepared = await pollRecoJob(prepareJob.jobId, "Preparing Reco", runToken);
        if (prepared?.status !== "awaiting_input") {
          throw new Error(prepared?.errors[0] || "The expired review could not be prepared again.");
        }
        if (!isRemoteBrowser()) setReviewJobId(prepared.jobId);
        const next = (prepared.data?.data?.reviewState ?? {}) as PurchaseReviewState;
        const resetPhases = installReview(next, { decisions: reviewState });
        setPageNote(
          resetPhases.length
            ? `Review expired and was prepared again. Decisions were reset for changed phases: ${resetPhases.join(", ")}.`
            : "Review expired and was prepared again. Compatible decisions were retained.",
        );
        return;
      }
      if (activeRunTokenRef.current !== runToken) {
        return;
      }
      activeRecoJobIdRef.current = job.jobId;

      const status = await pollRecoJob(job.jobId, "Running reconciliation", runToken, "hold-completion");
      if (status == null || status.status === "stopped") {
        return;
      }
      if (status.status === "done" && status.data?.status === "success") {
        const outputPath = status.data.data?.outputPath ?? "";
        setSuccessResult(makeRecoCompletion(status, status.data));
        setPageNote(config.readyNote);
        if (outputPath) void openRecoPath(outputPath, defaultDownloadDir, { selectFile: true }).catch(() => undefined);
        return;
      }
      throw new Error(status.errors[0] || status.data?.message || config.runErrorText);
    } catch (error) {
      const message = error instanceof Error ? error.message : config.runErrorText;
      settings.setPageError(message);
      // A job that has started keeps its dialog and Stop; otherwise the finally block closes it.
      setRunningState((current) => current?.stopDisabled ? { ...current, stopDisabled: false } : current);
      pushStatus("GENERAL_ERROR", message);
      if (reviewState) setPrologueState(reviewState);
      throw error;
    } finally {
      recoStartInFlightRef.current = false;
      if (activeRunTokenRef.current === runToken && activeRecoJobIdRef.current == null) {
        stopRequestedRef.current = false;
        finishRunning();
      }
    }
  }, [
    activeInputMode,
    config.pageTitle,
    config.readyNote,
    config.recoKind,
    config.runErrorText,
    config.tallyEnabled,
    config.workbookLabel,
    defaultDownloadDir,
    pollRecoJob,
    installReview, startRunning, finishRunning, purchaseMapping.applied, purchaseMapping.canRun,
    purchaseFile?.storedPath,
    selectedClient.gstinFolder,
    selectedPeriodList,
    setup,
    tallyState.importRef,
    gstr1Paths,
    gstr2bPaths,
    gstr3bPaths, annual8aPaths,
  ]);
  const handleDownloadMissing = useCallback(async () => {
    if (!prologueState?.missing_period_plan?.periods?.length) {
      return;
    }
    const futurePeriods = prologueState.missing_period_plan.periods.filter(
      (period) => normalizedMonthFromCompact(period) > currentMaxMonth,
    );
    if (futurePeriods.length > 0) {
      throw new Error(
        `${futurePeriods.map(normalizedMonthFromCompact).join(", ")} cannot be downloaded from the portal yet. Import the available files instead.`,
      );
    }
    const portal = await ensurePortalReady();
    if (portal.state !== "logged_in" || !portal.sessionId) {
      throw new Error(portal.message || "GST portal login is required before downloading missing returns.");
    }
    const jobId = await (config.recoKind === "purchase_vs_2b" ? startMissing2BDownload : startMissingPortalDownload)({
      sessionId: portal.sessionId,
      periods: prologueState.missing_period_plan.periods,
      returnType: config.missingDownloadReturnType,
    });
    setRunningState({ title: config.missingDownloadTitle, statusLine: "Starting missing-period download..." });
    try {
      for (;;) {
        const status = await getDownloadJob(jobId);
        setRunningState({ title: config.missingDownloadTitle, statusLine: status.message || config.missingDownloadProgressText, progress: status.progress });
        if (status.status === "running" || status.status === "background") {
          await new Promise((resolve) => window.setTimeout(resolve, 1000));
          continue;
        }
        if (status.status !== "done" && !status.index_error) {
          throw new Error(status.errors[0] || status.message || `${config.missingDownloadTitle} failed.`);
        }
        if (status.errors.length > (status.index_error ? 1 : 0)) {
          throw new Error(status.errors[0]);
        }
        if (status.files_downloaded < 1) {
          throw new Error("The GST portal download finished without producing any files. Please retry the missing-period download.");
        }
        if (!reviewJobId) setPrologueState(null);
        setPageNote(config.missingDownloadSuccessText);
        await settings.loadSettings();
        return;
      }
    } finally {
      setRunningState(null);
    }
  }, [config.missingDownloadProgressText, config.missingDownloadReturnType, config.missingDownloadSuccessText, config.missingDownloadTitle, config.recoKind, currentMaxMonth, ensurePortalReady, prologueState, reviewJobId, settings]);

  return {
    ...sourceInput,
    ...settings,
    pageNote,
    purchaseFile,
    purchaseStatusText,
    selectedPeriodList,
    setPageNote,
    setPrologueState,
    setSuccessResult,
    prologueState,
    restoredPhases,
    isStoppingReco,
    runReco,
    stopReco: handleStopReco,
    runningState,
    setup,
    sourceSummary,
    purchaseMapping,
    successResult,
    tallyState,
    handleDownloadMissing,
    reviewJobId,
    cancelReview,
    continueReview,
    handleOpenFile: () => successResult?.result.data?.outputPath ? openRecoPath(successResult.result.data.outputPath, defaultDownloadDir) : Promise.resolve(),
    handleOpenFolder: () => successResult?.result.data?.outputPath ? openRecoPath(successResult.result.data.outputPath, defaultDownloadDir, { selectFile: true }) : Promise.resolve(),
  };
}
