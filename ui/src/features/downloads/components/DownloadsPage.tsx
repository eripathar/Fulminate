import { useEffect, useMemo, useRef, useState } from "react";
import type { SelectedClient } from "../../clients/records";
import {
  buildDownloadBatchesForItems,
  buildSelectionItems,
  makeSelectionKey,
  splitSelectionConflicts,
} from "../downloadSelection";
import { useDownloadsExecution } from "../useDownloadsExecution";
import type { DownloadsExecutionState } from "../downloadsExecutionState";
import { useDownloadsExportPlan } from "../useDownloadsExportPlan";
import { useDownloadsExportQueue } from "../useDownloadsExportQueue";
import { useDownloadsMatrix } from "../useDownloadsMatrix";
import { openDownloadsPath } from "../api";
import { openOutputFolder } from "../../../shared/openOutputPath";
import type { DownloadSelectionKey } from "../records";
import { DownloadsActionBar } from "./DownloadsActionBar";
import { DownloadsConflictModal } from "./DownloadsConflictModal";
import { DownloadsExportDecisionModal } from "./DownloadsExportDecisionModal";
import { DownloadsLoginRequiredModal } from "./DownloadsLoginRequiredModal";
import { DownloadsExportQueueModal } from "./DownloadsExportQueueModal";
import { DownloadsMatrixTable } from "./DownloadsMatrixTable";
import { DownloadsStatusModal } from "./DownloadsStatusModal";
import type { AppStatusCategory } from "../../../app/status/AppStatusContext";
import { ConsoMissingModal } from "../../overview/components/ConsoMissingModal";
import type { PortalStatus } from "../../clients/records";
import { useModuleRegistry } from "../../../app/modules/useModuleRegistry";
import { visibleDownloads } from "../visibleDownloads";

type DownloadsPageProps = {
  executionState: DownloadsExecutionState;
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  ensurePortalReady: (signal?: AbortSignal) => Promise<PortalStatus>;
  onConnected: (payload: { clientId: string; sessionId: string; gstin: string; gstinFolder: string }) => void;
  onStatusEvent?: (category: AppStatusCategory, message: string) => void;
  onHeadedManualActive?: () => void;
  onNavigatePage: () => void;
};

export function DownloadsPage({ executionState, selectedClient, defaultDownloadDir, ensurePortalReady, onConnected: _onConnected, onStatusEvent, onHeadedManualActive, onNavigatePage }: DownloadsPageProps) {
  const { hasModule } = useModuleRegistry();
  const [selection, setSelection] = useState<Set<DownloadSelectionKey>>(() => new Set());
  const [hoveredPeriod, setHoveredPeriod] = useState("");
  const [hoveredColumn, setHoveredColumn] = useState("");
  const [collapsedFys, setCollapsedFys] = useState<Record<string, boolean>>({});
  const [showConflictModal, setShowConflictModal] = useState(false);
  const [validateExport, setValidateExport] = useState(false);
  const pendingLoginRef = useRef<AbortController | null>(null);
  const downloadButtonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => () => pendingLoginRef.current?.abort(), [selectedClient.clientId]);
  const matrix = useDownloadsMatrix({
    username: selectedClient.username,
    gstin: selectedClient.gstin,
    gstinFolder: selectedClient.gstinFolder,
    announceMissingIndex: true,
  });
  const effectiveMatrix = useMemo(() => visibleDownloads(matrix.data, hasModule), [hasModule, matrix.data]);
  const execution = useDownloadsExecution(executionState, {
    onStatusEvent,
    onHeadedManualActive,
  });
  const matrixErrorMessage = matrix.error instanceof Error ? matrix.error.message : "Failed to load downloads matrix.";
  const syncErrorMessage = matrix.data?.lastError?.trim() ?? "";
  useEffect(() => {
    if (syncErrorMessage) onStatusEvent?.("GENERAL_ERROR", syncErrorMessage);
  }, [syncErrorMessage, onStatusEvent]);
  const effectiveCollapsedFys = effectiveMatrix
    ? {
        ...Object.fromEntries(effectiveMatrix.financialYears.map((year, index) => [year.fy, index !== 0])),
        ...collapsedFys,
      }
    : {};

  const isSelectable = (period: string, columnKey: string) => {
    const row = effectiveMatrix?.financialYears.flatMap((year) => year.rows).find((item) => item.period === period);
    const cell = row?.cells[columnKey];
    if (!cell || !cell.actionable || cell.disabled) {
      return false;
    }
    return cell.state === "missing" || cell.state === "corrupt" || cell.state === "available";
  };

  const toggleSelection = (period: string, columnKey: string) => {
    if (!isSelectable(period, columnKey)) {
      return;
    }
    const key = makeSelectionKey(period, columnKey);
    setSelection((current) => {
      const next = new Set(current);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  };

  const toggleRowSelection = (period: string) => {
    const row = effectiveMatrix?.financialYears.flatMap((year) => year.rows).find((item) => item.period === period);
    if (!row) {
      return;
    }
    const keys = Object.keys(row.cells).filter((columnKey) => isSelectable(period, columnKey));
    const shouldSelect = keys.some((columnKey) => !selection.has(makeSelectionKey(period, columnKey)));
    setSelection((current) => {
      const next = new Set(current);
      for (const columnKey of keys) {
        const key = makeSelectionKey(period, columnKey);
        if (shouldSelect) {
          next.add(key);
        } else {
          next.delete(key);
        }
      }
      return next;
    });
  };

  const toggleFySelection = (fy: string) => {
    const year = effectiveMatrix?.financialYears.find((item) => item.fy === fy);
    if (!year) {
      return;
    }
    const keys = year.rows.flatMap((row) =>
      Object.keys(row.cells)
        .filter((columnKey) => isSelectable(row.period, columnKey))
        .map((columnKey) => makeSelectionKey(row.period, columnKey)),
    );
    const shouldSelect = keys.some((key) => !selection.has(key));
    setSelection((current) => {
      const next = new Set(current);
      for (const key of keys) {
        if (shouldSelect) {
          next.add(key);
        } else {
          next.delete(key);
        }
      }
      return next;
    });
  };

  const toggleFyColumnSelection = (fy: string, columnKey: string) => {
    const year = effectiveMatrix?.financialYears.find((item) => item.fy === fy);
    if (!year) {
      return;
    }
    const keys = year.rows
      .filter((row) => isSelectable(row.period, columnKey))
      .map((row) => makeSelectionKey(row.period, columnKey));
    if (!keys.length) {
      return;
    }
    const shouldSelect = keys.some((key) => !selection.has(key));
    setSelection((current) => {
      const next = new Set(current);
      for (const key of keys) {
        if (shouldSelect) {
          next.add(key);
        } else {
          next.delete(key);
        }
      }
      return next;
    });
  };

  const toggleAllSelection = () => {
    const keys = effectiveMatrix?.financialYears.flatMap((year) =>
      year.rows.flatMap((row) =>
        Object.keys(row.cells)
          .filter((columnKey) => isSelectable(row.period, columnKey))
          .map((columnKey) => makeSelectionKey(row.period, columnKey)),
      ),
    ) ?? [];
    const shouldSelect = keys.some((key) => !selection.has(key));
    setSelection(() => (shouldSelect ? new Set(keys) : new Set()));
  };

  const toggleFyExpanded = (fy: string) => {
    setCollapsedFys((current) => ({
      ...current,
      [fy]: !effectiveCollapsedFys[fy],
    }));
  };

  const selectionItems = useMemo(() => buildSelectionItems(effectiveMatrix, selection), [effectiveMatrix, selection]);
  const { downloadableItems, existingItems } = useMemo(() => splitSelectionConflicts(selectionItems), [selectionItems]);
  const exportPlan = useDownloadsExportPlan(selectionItems);
  const exportQueue = useDownloadsExportQueue({
    selectedClient,
    defaultDownloadDir,
    plan: exportPlan,
    validate: validateExport,
    ensurePortalReady,
    onStatusEvent,
    onRefresh: matrix.invalidate,
  });

  const runSelectedDownloads = async (conflictAction: "skip" | "overwrite") => {
    if (pendingLoginRef.current) return;
    const pending = new AbortController();
    pendingLoginRef.current = pending;
    const portal = await ensurePortalReady(pending.signal).finally(() => {
      pendingLoginRef.current = null;
    });
    if (pending.signal.aborted) return;
    if (portal.state !== "logged_in" || !portal.sessionId) {
      throw new Error(portal.message || "Portal login is required before starting downloads.");
    }
    _onConnected({
      clientId: selectedClient.clientId,
      sessionId: portal.sessionId,
      gstin: selectedClient.gstin,
      gstinFolder: selectedClient.gstinFolder,
    });
    const batches = buildDownloadBatchesForItems(selectionItems, conflictAction);
    await execution.runBatches({
      sessionId: portal.sessionId,
      batches,
      selectedItems: selectionItems,
      conflictAction,
      onComplete: async (results) => {
        setSelection((current) => {
          const next = new Set(current);
          for (const item of selectionItems) {
            if (["success", "skipped", "pending"].includes(results[item.key]?.status ?? "")) next.delete(item.key);
          }
          return next;
        });
        await matrix.invalidate();
      },
    });
  };

  const handleOpenFolder = async () => {
    const targetFolder = selectedClient.gstinFolder || selectedClient.gstin;
    if (!targetFolder || !defaultDownloadDir) {
      throw new Error("Client download folder is not ready yet.");
    }
    const normalizedBaseDir = defaultDownloadDir.replace(/[\\/]+$/, "");
    const normalizedTargetFolder = targetFolder.replace(/^[/\\]+|[/\\]+$/g, "");
    const folderPath = `${normalizedBaseDir}\\${normalizedTargetFolder}`;
    await openDownloadsPath(folderPath, defaultDownloadDir);
  };

  const handleDownload = async () => {
    if (pendingLoginRef.current || !selectionItems.length) {
      return;
    }
    if (existingItems.length) {
      setShowConflictModal(true);
      return;
    }
    await runSelectedDownloads("skip");
  };

  const handleClearSelection = () => {
    pendingLoginRef.current?.abort();
    setSelection(new Set());
  };

  return (
    <section className="downloads-page" data-testid="downloads-page">
      <div className="downloads-matrix-shell">
        {matrix.isLoading ? <div className="downloads-loading">Loading downloads matrix...</div> : null}
        {matrix.error ? <div className="downloads-loading">{matrixErrorMessage}</div> : null}
        {!matrix.error && syncErrorMessage ? <div className="downloads-error-note">{syncErrorMessage}</div> : null}
        {effectiveMatrix ? (
          <DownloadsMatrixTable
            collapsedFys={effectiveCollapsedFys}
            matrix={effectiveMatrix}
            selection={selection}
            hoveredPeriod={hoveredPeriod}
            hoveredColumn={hoveredColumn}
            isSelectable={isSelectable}
            onToggleAllSelection={toggleAllSelection}
            onToggleFyExpanded={toggleFyExpanded}
            onToggleFySelection={toggleFySelection}
            onToggleFyColumnSelection={toggleFyColumnSelection}
            onToggleRowSelection={toggleRowSelection}
            onToggleSelection={toggleSelection}
            onAddSelection={(keys) => setSelection((current) => new Set([...current, ...keys]))}
            onHoveredPeriodChange={setHoveredPeriod}
            onHoveredColumnChange={setHoveredColumn}
            gstinFolder={selectedClient.gstinFolder}
            page={1}
            onNavigatePage={onNavigatePage}
          />
        ) : null}
        {effectiveMatrix ? (
          <DownloadsActionBar
            downloadButtonRef={downloadButtonRef}
            isRescanning={matrix.syncMutation.isPending || Boolean(matrix.data?.syncInProgress)}
            needsRebuild={matrix.data?.indexState === "damaged"}
            onRescan={() => void matrix.syncMutation.mutateAsync(matrix.data?.indexState === "damaged").catch((error) => {
              onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Rescan could not be started.");
            })}
            selectedCount={selectionItems.length}
            isBusy={execution.summary.isRunning || exportQueue.modalState.isBusy || exportQueue.missingActionBusy}
            canOpenFolder={Boolean(defaultDownloadDir && (selectedClient.gstinFolder || selectedClient.gstin))}
            validate={validateExport}
            canValidate={exportPlan.hasValidationTargets}
            onClear={handleClearSelection}
            onOpenFolder={() => void handleOpenFolder().catch((error) => {
              onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open the client folder.");
            })}
            onDownload={() => void handleDownload().catch(() => undefined)}
            onExport={() => void exportQueue.startExport().catch((error) => {
              onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Export failed.");
            })}
            onValidateChange={setValidateExport}
          />
        ) : null}
      </div>
      {showConflictModal ? (
        <DownloadsConflictModal
          existingItems={existingItems}
          directItemsCount={downloadableItems.length}
          onClose={() => setShowConflictModal(false)}
          onSkipExisting={() => {
            setShowConflictModal(false);
            void runSelectedDownloads("skip").catch(() => undefined);
          }}
          onOverwriteExisting={() => {
            setShowConflictModal(false);
            void runSelectedDownloads("overwrite").catch(() => undefined);
          }}
        />
      ) : null}
      {execution.summary.isOpen ? (
        <DownloadsStatusModal
          downloadButtonRef={downloadButtonRef}
          title={execution.summary.title}
          message={execution.summary.message}
          isRunning={execution.summary.isRunning}
          isCancelling={execution.summary.isCancelling}
          completedBatches={execution.summary.completedBatches}
          totalBatches={execution.summary.totalBatches}
          filesDownloaded={execution.summary.filesDownloaded}
          stats={execution.summary.stats}
          errors={execution.summary.errors}
          itemResults={execution.summary.itemResults}
          activeDownload={execution.summary.activeDownload}
          filingPrompt={execution.summary.filingPrompt}
          filingReplyBusy={execution.filingReplyBusy}
          onFilingDecision={(download) => void execution.decideFiling(download)}
          onClose={execution.closeSummary} onMinimise={execution.closeSummary}
          onCancel={() => void execution.cancelActiveDownload().catch((error) => {
            onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Could not stop the active download.");
          })}
          onKeepActiveDownload={execution.keepActiveDownload}
          onReplaceActiveDownload={execution.replaceActiveDownload}
        />
      ) : null}
      {exportQueue.activeConsoJob?.status === "awaiting_input" && exportQueue.activeConsoJob.missingPayload ? (
        <ConsoMissingModal
          missingPayload={exportQueue.activeConsoJob.missingPayload}
          availableActions={exportQueue.activeConsoJob.availableActions}
          message={exportQueue.activeConsoJob.lastMessage || exportQueue.activeConsoJob.message}
          isBusy={exportQueue.missingActionBusy}
          onAction={(action) => {
            void exportQueue.handleMissingAction(action);
          }}
          onClose={() => {
            void exportQueue.handleMissingAction("cancel");
          }}
        />
      ) : null}
      <DownloadsExportDecisionModal
        isOpen={Boolean(exportQueue.decisionPrompt)}
        label={exportQueue.decisionPrompt?.label ?? ""}
        message={exportQueue.decisionPrompt?.message ?? ""}
        onContinue={() => exportQueue.handleDecision("continue")}
        onStop={() => exportQueue.handleDecision("stop")}
      />
      <DownloadsLoginRequiredModal
        isOpen={Boolean(exportQueue.loginPrompt)}
        isBusy={exportQueue.loginBusy}
        message={exportQueue.loginPrompt ?? ""}
        onLogin={() => void exportQueue.handleLoginChoice("login")}
        onCancel={() => void exportQueue.handleLoginChoice("cancel")}
      />
      <DownloadsExportQueueModal
        isOpen={
          !exportQueue.decisionPrompt
          && !exportQueue.loginPrompt
          && exportQueue.activeConsoJob?.status !== "awaiting_input"
          && (exportQueue.modalState.isBusy || exportQueue.modalState.results.length > 0)
        }
        isBusy={exportQueue.modalState.isBusy}
        currentLabel={exportQueue.modalState.currentLabel}
        currentMessage={exportQueue.modalState.currentMessage}
        completedJobs={exportQueue.modalState.completedJobs}
        totalJobs={exportQueue.modalState.totalJobs}
        stoppedEarly={exportQueue.modalState.stoppedEarly}
        results={exportQueue.modalState.results}
        onOpenFolder={(outputPath) => {
          void openOutputFolder(outputPath, defaultDownloadDir).catch((error) => {
            onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open the result folder.");
          });
        }}
        onClose={exportQueue.closeSummary}
      />
    </section>
  );
}
