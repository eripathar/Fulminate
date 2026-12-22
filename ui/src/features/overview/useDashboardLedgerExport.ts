import { useCallback, useState } from "react";
import dayjs from "dayjs";
import { fetchDownloadsMatrix, getLedgerExportJob, startLedgerExportJob } from "../downloads/api";
import { type LedgerKind } from "../downloads/records";
import type { ConsoMissingPayload } from "./consoRecords";
import type { SelectedClient } from "../clients/records";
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
  results: QueueResultItem[];
  isBusy: boolean;
  stoppedEarly: boolean;
};

type LedgerMissingState = {
  kind: LedgerKind;
  payload: ConsoMissingPayload;
  availablePeriods: string[];
  message: string;
} | null;

type UseDashboardLedgerExportArgs = {
  selectedClient: SelectedClient | null;
  defaultDownloadDir: string;
  fromMonth: string;
  toMonth: string;
  pushStatus: (category: AppStatusCategory, message: string) => void;
};

const LEDGER_LABELS: Record<LedgerKind, string> = {
  ECL: "ECL",
  ECRL: "ECrL",
  ECRR: "ECRR",
};

const LEDGER_MISSING_LABELS: Record<LedgerKind, keyof ConsoMissingPayload> = {
  ECL: "ECL CSV",
  ECRL: "ECrL CSV",
  ECRR: "ECRR CSV",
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

export function useDashboardLedgerExport({
  selectedClient,
  defaultDownloadDir,
  fromMonth,
  toMonth,
  pushStatus,
}: UseDashboardLedgerExportArgs) {
  const [modalState, setModalState] = useState<QueueModalState>(() => buildInitialModalState());
  const [missingState, setMissingState] = useState<LedgerMissingState>(null);

  const closeSummary = useCallback(() => {
    setModalState(buildInitialModalState());
  }, []);

  const runLedgerExport = useCallback(async (kind: LedgerKind, periods: string[]) => {
    const label = `${LEDGER_LABELS[kind]} export`;
    setModalState({
      completedJobs: 0,
      totalJobs: 1,
      currentLabel: label,
      currentMessage: `Starting ${LEDGER_LABELS[kind]} export...`,
      results: [],
      isBusy: true,
      stoppedEarly: false,
    });
    pushStatus("CONSO_PROGRESS", `Starting ${LEDGER_LABELS[kind]} export...`);

    try {
      let current = await startLedgerExportJob({
        baseDir: defaultDownloadDir,
        gstinFolder: selectedClient?.gstinFolder ?? "",
        ledgerKind: kind,
        periods,
      });

      while (current.status === "running") {
        setModalState((existing) => ({
          ...existing,
          currentLabel: label,
          currentMessage: current.message || `Running ${LEDGER_LABELS[kind]} export...`,
          isBusy: true,
        }));
        await sleep(1000);
        current = await getLedgerExportJob(current.jobId);
      }

      if (current.status === "done") {
        setModalState({
          completedJobs: 1,
          totalJobs: 1,
          currentLabel: "Export complete",
          currentMessage: current.message || `${LEDGER_LABELS[kind]} export completed.`,
          results: [{
            key: kind,
            label,
            status: "done",
            message: current.message || `${LEDGER_LABELS[kind]} export completed.`,
            outputPath: current.outputPath,
            errors: current.errors,
          }],
          isBusy: false,
          stoppedEarly: false,
        });
        pushStatus("CONSO_PROGRESS", current.message || `${LEDGER_LABELS[kind]} export completed.`);
        return;
      }

      const message = current.errors[0] || current.message || `${LEDGER_LABELS[kind]} export failed.`;
      setModalState({
        completedJobs: 0,
        totalJobs: 1,
        currentLabel: "Export failed",
        currentMessage: message,
        results: [{
          key: kind,
          label,
          status: "error",
          message,
          outputPath: current.outputPath,
          errors: current.errors,
        }],
        isBusy: false,
        stoppedEarly: false,
      });
      pushStatus("GENERAL_ERROR", message);
    } catch (error) {
      const message = error instanceof Error ? error.message : `${LEDGER_LABELS[kind]} export failed.`;
      setModalState({
        completedJobs: 0,
        totalJobs: 1,
        currentLabel: "Export failed",
        currentMessage: message,
        results: [{
          key: kind,
          label,
          status: "error",
          message,
          errors: [message],
        }],
        isBusy: false,
        stoppedEarly: false,
      });
      pushStatus("GENERAL_ERROR", message);
    }
  }, [defaultDownloadDir, pushStatus, selectedClient?.gstinFolder]);

  const launchLedgerExport = useCallback(async (
    kind: LedgerKind,
    periodOverride?: { fromMonth: string; toMonth: string },
  ) => {
    if (!selectedClient?.gstinFolder) {
      throw new Error("This client does not have a detected GSTIN folder in Downloads.");
    }

    const requestedPeriods = buildPeriods(
      periodOverride?.fromMonth ?? fromMonth,
      periodOverride?.toMonth ?? toMonth,
    );
    if (!requestedPeriods.length) {
      throw new Error("Select a valid topbar month range first.");
    }

    const matrix = await fetchDownloadsMatrix({
      gstinFolder: selectedClient.gstinFolder,
      gstin: selectedClient.gstin,
    });
    const requestedPeriodSet = new Set(requestedPeriods);
    const availablePeriods: string[] = [];
    const missingPeriods: string[] = [];

    for (const year of matrix.financialYears) {
      for (const row of year.rows) {
        if (!requestedPeriodSet.has(row.period)) {
          continue;
        }
        const cell = row.cells[kind];
        if (cell?.state === "available") {
          availablePeriods.push(row.period);
        } else {
          missingPeriods.push(row.period);
        }
      }
    }

    if (missingPeriods.length) {
      setMissingState({
        kind,
        availablePeriods,
        message: availablePeriods.length
          ? `${LEDGER_LABELS[kind]} data is missing for some selected periods. Import missing returns, export available periods, or cancel.`
          : `${LEDGER_LABELS[kind]} data is missing for all selected periods. Import missing returns or cancel.`,
        payload: {
          [LEDGER_MISSING_LABELS[kind]]: missingPeriods,
        },
      });
      return;
    }

    await runLedgerExport(kind, availablePeriods);
  }, [fromMonth, runLedgerExport, selectedClient?.gstin, selectedClient?.gstinFolder, toMonth]);

  const handleMissingAction = useCallback(async (action: string) => {
    if (!missingState) {
      return;
    }
    if (action === "cancel") {
      setMissingState(null);
      pushStatus("CONSO_PROGRESS", `${LEDGER_LABELS[missingState.kind]} export cancelled.`);
      return;
    }
    if (action === "proceed") {
      if (!missingState.availablePeriods.length) {
        throw new Error(`No ${LEDGER_LABELS[missingState.kind]} periods are available yet.`);
      }
      const nextKind = missingState.kind;
      const periods = [...missingState.availablePeriods];
      setMissingState(null);
      await runLedgerExport(nextKind, periods);
    }
  }, [missingState, pushStatus, runLedgerExport]);

  const handleImportedReturns = useCallback(async () => {
    if (!missingState) {
      return;
    }
    const nextKind = missingState.kind;
    setMissingState(null);
    await launchLedgerExport(nextKind);
  }, [launchLedgerExport, missingState]);

  return {
    modalState,
    missingState,
    closeSummary,
    handleMissingAction,
    handleImportedReturns,
    launchLedgerExport,
  };
}
