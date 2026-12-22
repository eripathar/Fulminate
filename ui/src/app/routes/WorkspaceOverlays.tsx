import { WorkflowWaitingContext } from "../../shared/components/WorkflowWaitingStatus";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { lazy, useEffect, useState } from "react";
import { DownloadsExportQueueModal } from "../../features/downloads/components/DownloadsExportQueueModal";
import { ConsoMissingModal } from "../../features/overview/components/ConsoMissingModal";
import { ConsoAmendmentTraceModal } from "../../features/overview/components/ConsoAmendmentTraceModal";
import { ConsoRunModal } from "../../features/overview/components/ConsoRunModal";
import { PurchaseRecoRunningModal } from "../../features/reconciliation/components/purchase-reco/PurchaseRecoStatusModal";
import { RefundRunModal } from "../../features/overview/components/RefundRunModal";
import { RefundWorkbookModal } from "../../features/overview/components/RefundWorkbookModal";
import { ReturnImportReviewModal } from "../../features/returnImport/ReturnImportReviewModal";
import { useReturnImportFlow } from "../../features/returnImport/useReturnImportFlow";
import { openOutputFolder } from "../../shared/openOutputPath";
import { LazyFeatureBoundary } from "../../shared/components/LazyFeatureBoundary";
import { CommandPalette } from "../shell/CommandPalette";
import { useAppUpdateNotices } from "../notifications/useAppUpdateNotices";
import type { GlobalSettings } from "../settings/records";
import type { getWorkspaceCommands } from "../commands/commandRegistry";
import type { DashboardOperations } from "./DashboardOperations";
import type { useClientWorkspace } from "./useClientWorkspace";
import type { useWorkspaceRuntime } from "./useWorkspaceRuntime";
import type { Dispatch, SetStateAction } from "react";
const GlobalSettingsModal = lazy(() => import("../settings/GlobalSettingsModal").then((module) => ({ default: module.GlobalSettingsModal })));
type WorkspaceOverlaysProps = {
  workspace: ReturnType<typeof useClientWorkspace>;
  globalSettings: GlobalSettings | null;
  isLoadingSettings: boolean;
  settingsLoadError: string;
  settingsOpen: boolean;
  setSettingsOpen: (value: boolean) => void;
  setGlobalSettings: Dispatch<SetStateAction<GlobalSettings | null>>;
  isCommandPaletteOpen: boolean;
  setIsCommandPaletteOpen: (value: boolean) => void;
  workspaceCommands: ReturnType<typeof getWorkspaceCommands>;
  executeCommand: ReturnType<typeof useWorkspaceRuntime>["executeCommand"];
  dashboardConso: ReturnType<typeof DashboardOperations>["dashboardConso"];
  dashboardPdfMerge: ReturnType<typeof DashboardOperations>["dashboardPdfMerge"];
  dashboardLedgers: ReturnType<typeof DashboardOperations>["dashboardLedgers"];
  dashboardGstr1Vs3bReco: ReturnType<typeof DashboardOperations>["dashboardGstr1Vs3bReco"];
  dashboardRefund: ReturnType<typeof DashboardOperations>["dashboardRefund"];
  ledgersAvailable: boolean;
  postStatus: (category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR", message: string) => void;
};

export function WorkspaceOverlays({
  workspace,
  globalSettings,
  isLoadingSettings,
  settingsLoadError,
  settingsOpen,
  setSettingsOpen,
  setGlobalSettings,
  isCommandPaletteOpen,
  setIsCommandPaletteOpen,
  workspaceCommands,
  executeCommand,
  dashboardConso,
  dashboardPdfMerge,
  dashboardLedgers,
  dashboardGstr1Vs3bReco,
  dashboardRefund,
  ledgersAvailable,
  postStatus,
}: WorkspaceOverlaysProps) {
  const [settingsPage, setSettingsPage] = useState<"general" | "notifications" | "llm" | "mcp-access">("general");
  useAppUpdateNotices(globalSettings?.upcomingEnabled === true && globalSettings.upcomingUpdatesEnabled === true);
  const returnImport = useReturnImportFlow(
    workspace.selectedClient,
    workspace.clientsResponse?.defaultDownloadDir ?? "",
  );
  useEffect(() => {
    const openNotifications = () => { setSettingsPage("notifications"); setSettingsOpen(true); };
    window.addEventListener("fulminate:schedule-settings", openNotifications);
    return () => window.removeEventListener("fulminate:schedule-settings", openNotifications);
  }, [setSettingsOpen]);

  return (
    <>
      {workspace.selectedClient ? (
        <CommandPalette
          isOpen={isCommandPaletteOpen}
          commands={workspaceCommands}
          onClose={() => setIsCommandPaletteOpen(false)}
          onExecute={(command) => {
            void executeCommand(command);
          }}
        />
      ) : null}
      {(dashboardConso.failureMessage || (dashboardConso.job && (dashboardConso.job.status === "done" || dashboardConso.job.status === "error"))) ? (
        <ConsoRunModal
          job={dashboardConso.job}
          failureMessage={dashboardConso.failureMessage}
          onClose={dashboardConso.closeJob}
          onOpenFile={() => {
            void dashboardConso.openResultFile().catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open Conso file.");
            });
          }}
          onOpenFolder={() => {
            void dashboardConso.openResultFolder().catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open Conso folder.");
            });
          }}
        />
      ) : null}
      {dashboardConso.isLaunching || dashboardConso.job?.status === "running" || dashboardConso.job?.status === "stopping" ? (
        <PurchaseRecoRunningModal
          title="Running consolidation"
          activityTimeline progress={dashboardConso.job?.status === "running" ? dashboardConso.job.progress : undefined} logLines={dashboardConso.job?.status === "running" ? dashboardConso.job.messages : []}
          statusLine={dashboardConso.job?.status === "stopping" ? dashboardConso.job.lastMessage || "Stopping consolidation safely..." : dashboardConso.job?.status === "running" ? dashboardConso.job.lastMessage || dashboardConso.job.message || "Running consolidation..." : "Starting consolidation..."}
          showTimers
          startedAt={dashboardConso.startedAt ?? undefined}
          isStopping={dashboardConso.job?.status === "stopping"}
          onStop={dashboardConso.job && !isRemoteBrowser() ? () => { void dashboardConso.submitMissingAction("cancel").catch((error: Error) => postStatus("GENERAL_ERROR", error.message)); } : undefined}
        />
      ) : null}
      {dashboardConso.job?.status === "awaiting_input" && dashboardConso.job.missingPayload ? (
        <WorkflowWaitingContext.Provider value><ConsoMissingModal
          missingPayload={dashboardConso.job.missingPayload}
          availableActions={dashboardConso.job.availableActions}
          message={dashboardConso.job.lastMessage || dashboardConso.job.message}
          onImportFolder={() => {
            const missingPayload = dashboardConso.job?.missingPayload;
            if (!missingPayload) return;
            void returnImport.start({
              missing: missingPayload,
              onComplete: async () => {
                await dashboardConso.submitMissingAction("proceed");
              },
            }).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not review return files.");
            });
          }}
          onAction={(action) => {
            void dashboardConso.submitMissingAction(action).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not continue Conso job.");
            });
          }}
          onClose={() => {
            void dashboardConso.submitMissingAction("cancel").catch(() => undefined);
          }}
        /></WorkflowWaitingContext.Provider>
      ) : null}
      {dashboardConso.job?.status === "awaiting_input" && !dashboardConso.job.missingPayload && dashboardConso.job.inputPrompt ? (
        <WorkflowWaitingContext.Provider value><ConsoAmendmentTraceModal
          prompt={dashboardConso.job.inputPrompt}
          onAction={(action) => {
            void dashboardConso.submitMissingAction(action).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not continue Conso staging.");
            });
          }}
          onClose={() => { void dashboardConso.submitMissingAction("cancel").catch(() => undefined); }}
        /></WorkflowWaitingContext.Provider>
      ) : null}
      {dashboardPdfMerge.job?.status === "awaiting_input" && dashboardPdfMerge.job.missingPayload ? (
        <ConsoMissingModal
          missingPayload={dashboardPdfMerge.job.missingPayload}
          message={dashboardPdfMerge.job.message}
          onImportFolder={() => {
            const missingPayload = dashboardPdfMerge.job?.missingPayload;
            if (!missingPayload) return;
            void returnImport.start({
              missing: missingPayload,
              onComplete: async () => {
                await dashboardPdfMerge.handleMissingAction("proceed");
              },
            }).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not review return files.");
            });
          }}
          onAction={(action) => {
            void dashboardPdfMerge.handleMissingAction(action).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not continue PDF merge.");
            });
          }}
          onClose={() => {
            void dashboardPdfMerge.handleMissingAction("cancel").catch(() => undefined);
          }}
        />
      ) : null}
      {ledgersAvailable && dashboardLedgers.missingState ? (
        <ConsoMissingModal
          missingPayload={dashboardLedgers.missingState.payload}
          message={dashboardLedgers.missingState.message}
          onImportFolder={() => {
            const missingState = dashboardLedgers.missingState;
            if (!missingState) return;
            void returnImport.start({
              missing: missingState.payload,
              onComplete: dashboardLedgers.handleImportedReturns,
            }).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not review ledger files.");
            });
          }}
          onAction={(action) => {
            void dashboardLedgers.handleMissingAction(action).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not continue ledger export.");
            });
          }}
          onClose={() => {
            void dashboardLedgers.handleMissingAction("cancel").catch(() => undefined);
          }}
        />
      ) : null}
      {dashboardGstr1Vs3bReco.missingState ? (
        <WorkflowWaitingContext.Provider value><ConsoMissingModal
          missingPayload={dashboardGstr1Vs3bReco.missingState.payload}
          message={dashboardGstr1Vs3bReco.missingState.message}
          onImportFolder={() => {
            const missingState = dashboardGstr1Vs3bReco.missingState;
            if (!missingState) return;
            void returnImport.start({
              missing: missingState.payload,
              onComplete: dashboardGstr1Vs3bReco.handleImportedReturns,
            }).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not review return files.");
            });
          }}
          onAction={(action) => {
            void dashboardGstr1Vs3bReco.handleMissingAction(action).catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not continue GSTR1 vs 3B reconciliation.");
            });
          }}
          onClose={() => {
            void dashboardGstr1Vs3bReco.handleMissingAction("cancel").catch(() => undefined);
          }}
        /></WorkflowWaitingContext.Provider>
      ) : null}
      {returnImport.review ? (
        <ReturnImportReviewModal
          review={returnImport.review}
          selectedIds={returnImport.selectedIds}
          conflictAction={returnImport.conflictAction}
          isBusy={returnImport.isBusy}
          message={returnImport.message}
          onSelectedIdsChange={returnImport.setSelectedIds}
          onConflictActionChange={returnImport.setConflictAction}
          onChooseAnotherFolder={() => {
            void returnImport.chooseAndReview().catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not review return files.");
            });
          }}
          onImport={() => {
            void returnImport.execute().catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not import selected returns.");
            });
          }}
          onClose={returnImport.close}
        />
      ) : null}
      {ledgersAvailable ? <DownloadsExportQueueModal
        isOpen={dashboardLedgers.modalState.isBusy || dashboardLedgers.modalState.results.length > 0}
        isBusy={dashboardLedgers.modalState.isBusy}
        currentLabel={dashboardLedgers.modalState.currentLabel}
        currentMessage={dashboardLedgers.modalState.currentMessage}
        completedJobs={dashboardLedgers.modalState.completedJobs}
        totalJobs={dashboardLedgers.modalState.totalJobs}
        stoppedEarly={dashboardLedgers.modalState.stoppedEarly}
        results={dashboardLedgers.modalState.results}
        onOpenFolder={(outputPath) => {
          void openOutputFolder(outputPath, workspace.clientsResponse?.defaultDownloadDir ?? "").catch((error: unknown) => {
            postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open the result folder.");
          });
        }}
        onClose={dashboardLedgers.closeSummary}
      /> : null}
      {dashboardGstr1Vs3bReco.modalState.isBusy ? <PurchaseRecoRunningModal title="Running reconciliation" activityTimeline showTimers statusLine={dashboardGstr1Vs3bReco.modalState.currentMessage} logLines={dashboardGstr1Vs3bReco.modalState.logLines} progress={dashboardGstr1Vs3bReco.modalState.progress} /> : <DownloadsExportQueueModal
        isOpen={dashboardGstr1Vs3bReco.modalState.results.length > 0}
        isBusy={dashboardGstr1Vs3bReco.modalState.isBusy}
        currentLabel={dashboardGstr1Vs3bReco.modalState.currentLabel}
        currentMessage={dashboardGstr1Vs3bReco.modalState.currentMessage}
        completedJobs={dashboardGstr1Vs3bReco.modalState.completedJobs}
        totalJobs={dashboardGstr1Vs3bReco.modalState.totalJobs}
        stoppedEarly={dashboardGstr1Vs3bReco.modalState.stoppedEarly}
        results={dashboardGstr1Vs3bReco.modalState.results}
        onOpenFolder={(outputPath) => {
          void openOutputFolder(outputPath, workspace.clientsResponse?.defaultDownloadDir ?? "").catch((error: unknown) => {
            postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open the result folder.");
          });
        }}
        onClose={dashboardGstr1Vs3bReco.closeSummary}
      />}
      <RefundWorkbookModal
        isOpen={dashboardRefund.launchState.isOpen}
        clientLabel={workspace.selectedClient?.displayName ?? ""}
        fyLabel={`FY ${dashboardRefund.selection.fy}`}
        periodLabel={dashboardRefund.selection.periodLabel}
        higherRate={dashboardRefund.launchState.draft.higherRate}
        lowerRate={dashboardRefund.launchState.draft.lowerRate}
        submitError={dashboardRefund.launchState.submitError}
        onHigherRateChange={(value) => dashboardRefund.updateDraft({ higherRate: value })}
        onLowerRateChange={(value) => dashboardRefund.updateDraft({ lowerRate: value })}
        onClose={dashboardRefund.closeLaunchDialog}
        onSubmit={dashboardRefund.submitLaunch}
      />
      {dashboardRefund.job ? (
        <RefundRunModal
          job={dashboardRefund.job}
          onClose={dashboardRefund.closeJob}
          onOpenFolder={() => {
            void dashboardRefund.openResultFolder().catch((error: unknown) => {
              postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open refund folder.");
            });
          }}
        />
      ) : null}
      {settingsOpen ? (
        <LazyFeatureBoundary label="Settings" onClose={() => { setSettingsOpen(false); setSettingsPage("general"); }}><GlobalSettingsModal
          settings={globalSettings}
          isLoading={isLoadingSettings}
          loadError={settingsLoadError}
          onClose={() => { setSettingsOpen(false); setSettingsPage("general"); }}
          onSettingsChange={setGlobalSettings}
          initialPage={settingsPage}
          currentClient={workspace.selectedClient}
        /></LazyFeatureBoundary>
      ) : null}
      {workspace.toastMessage ? <div className="app-toast">{workspace.toastMessage}</div> : null}
    </>
  );
}
