import { useCallback, useMemo, useState } from "react";
import dayjs from "dayjs";
import type { SelectedClient } from "../clients/records";
import type { AppStatusCategory } from "../../app/status/AppStatusContext";
import { formatMonthDisplay, getFYFromMonth } from "../../shared/hooks/useDateFilter";
import { openOutputFolder } from "../../shared/openOutputPath";
import { getRefundWorkbookJob, startRefundWorkbookJob } from "./refundApi";
import type { RefundWorkbookJobStatus } from "./refundRecords";

type RefundDraft = {
  higherRate: string;
  lowerRate: string;
};

type RefundLaunchState = {
  isOpen: boolean;
  draft: RefundDraft;
  submitError: string;
};

type UseDashboardRefundArgs = {
  selectedClient: SelectedClient | null;
  defaultDownloadDir: string;
  fromMonth: string;
  toMonth: string;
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

export function useDashboardRefund({
  selectedClient,
  defaultDownloadDir,
  fromMonth,
  toMonth,
  pushStatus,
}: UseDashboardRefundArgs) {
  const [launchState, setLaunchState] = useState<RefundLaunchState>({
    isOpen: false,
    draft: { higherRate: "", lowerRate: "" },
    submitError: "",
  });
  const [job, setJob] = useState<RefundWorkbookJobStatus | null>(null);

  const selection = useMemo(() => {
    const fromFy = getFYFromMonth(fromMonth);
    const toFy = getFYFromMonth(toMonth);
    return {
      fy: fromFy.displayLabel,
      periodLabel:
        fromMonth === toMonth
          ? formatMonthDisplay(fromMonth)
          : `${formatMonthDisplay(fromMonth)} to ${formatMonthDisplay(toMonth)}`,
      isSingleFy: fromFy.displayLabel === toFy.displayLabel,
      periods: buildPeriods(fromMonth, toMonth),
    };
  }, [fromMonth, toMonth]);

  const pollJob = useCallback(async (jobId: string) => {
    while (true) {
      const next = await getRefundWorkbookJob(jobId);
      setJob(next);
      if (next.lastMessage) {
        pushStatus("CONSO_PROGRESS", next.lastMessage);
      }
      if (next.status === "done" || next.status === "error") {
        if (next.status === "error" && next.errors[0]) {
          pushStatus("GENERAL_ERROR", next.errors[0]);
        }
        return next;
      }
      await sleep(1200);
    }
  }, [pushStatus]);

  const openLaunchDialog = useCallback(() => {
    if (!selectedClient?.gstinFolder) {
      throw new Error("This client does not have a detected GSTIN folder in Downloads.");
    }
    setLaunchState({
      isOpen: true,
      draft: { higherRate: "", lowerRate: "" },
      submitError: "",
    });
  }, [selectedClient?.gstinFolder]);

  const closeLaunchDialog = useCallback(() => {
    setLaunchState((current) => ({ ...current, isOpen: false, submitError: "" }));
  }, []);

  const updateDraft = useCallback((patch: Partial<RefundDraft>) => {
    setLaunchState((current) => ({
      ...current,
      draft: { ...current.draft, ...patch },
      submitError: "",
    }));
  }, []);

  const submitLaunch = useCallback(async () => {
    if (!selectedClient?.gstinFolder) {
      throw new Error("This client does not have a detected GSTIN folder in Downloads.");
    }
    if (!selection.isSingleFy) {
      const message = "Refund workbook currently supports one financial year at a time. Narrow the topbar range and retry.";
      setLaunchState((current) => ({ ...current, submitError: message }));
      throw new Error(message);
    }
    const higherRate = Number.parseFloat(launchState.draft.higherRate);
    const lowerRate = Number.parseFloat(launchState.draft.lowerRate);
    if (!Number.isFinite(higherRate) || !Number.isFinite(lowerRate)) {
      const message = "Enter valid higher and lower tax rates.";
      setLaunchState((current) => ({ ...current, submitError: message }));
      throw new Error(message);
    }

    pushStatus("CONSO_PROGRESS", "Starting refund workbook...");
    const started = await startRefundWorkbookJob({
      baseDir: defaultDownloadDir,
      gstinFolder: selectedClient.gstinFolder,
      gstin: selectedClient.gstin,
      fy: selection.fy,
      periods: selection.periods,
      higherRate,
      lowerRate,
    });
    setLaunchState((current) => ({ ...current, isOpen: false, submitError: "" }));
    setJob(started);
    return pollJob(started.jobId);
  }, [defaultDownloadDir, launchState.draft.higherRate, launchState.draft.lowerRate, pollJob, pushStatus, selectedClient?.gstin, selectedClient?.gstinFolder, selection.fy, selection.isSingleFy, selection.periods]);

  const closeJob = useCallback(() => {
    setJob(null);
  }, []);

  const openResultFolder = useCallback(async () => {
    const outputPath = job?.outputPath ?? "";
    if (!outputPath) {
      throw new Error("Refund output folder is not available.");
    }
    await openOutputFolder(outputPath, defaultDownloadDir);
  }, [defaultDownloadDir, job?.outputPath]);

  return {
    launchState,
    job,
    selection,
    openLaunchDialog,
    closeLaunchDialog,
    updateDraft,
    submitLaunch,
    openResultFolder,
    closeJob,
  };
}
