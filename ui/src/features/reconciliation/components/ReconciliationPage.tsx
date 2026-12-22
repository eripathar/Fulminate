import { WorkflowWaitingContext } from "../../../shared/components/WorkflowWaitingStatus";
import { useRef, useState } from "react";
import { WorkspacePageHeader } from "../../../app/shell/WorkspacePageHeader";
import type { SelectedClient } from "../../clients/records";
import { ConsoMissingModal } from "../../overview/components/ConsoMissingModal";
import { ReturnImportReviewModal } from "../../returnImport/ReturnImportReviewModal";
import { ReturnSourceDataPanel } from "../../returnImport/ReturnSourceDataPanel";
import { ReturnSourceCard } from "../../returnImport/ReturnSourceCard";
import { useReturnImportFlow } from "../../returnImport/useReturnImportFlow";
import type { RecoKind } from "../records";
import { SharedRecoRunFooter, SharedRecoWorkspace } from "./reco-settings/SharedRecoWorkspace";
import { PurchaseRecoRunningModal, RecoResultNote } from "./purchase-reco/PurchaseRecoStatusModal";
import { useThreeBRecoFlow } from "./useThreeBRecoFlow";
import "../../../styles/purchase-reco-page.css";
import "../../../styles/purchase-reco-basic.css";
import "../../../styles/purchase-reco-buttons.css";

type Props = {
  initialKind: Extract<RecoKind, "gstr1_vs_3b" | "gstr3b_vs_2b">;
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  selectedPeriods: string[];
  onNavigateBack: () => void;
  ensurePortalReady: () => Promise<{ state: string; sessionId?: string | null; message: string }>;
  postStatus: (category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR", message: string) => void;
};

export function ReconciliationPage(props: Props) {
  const [gstr1PdfPaths, setGstr1PdfPaths] = useState<string[]>([]);
  const [gstr2bPaths, setGstr2bPaths] = useState<string[]>([]);
  const [gstr3bPaths, setGstr3bPaths] = useState<string[]>([]);
  const cleanupRefs = useRef<Array<(() => Promise<void>) | null>>([]);
  const returnImport = useReturnImportFlow(props.selectedClient, props.defaultDownloadDir);
  const cleanup = async () => {
    for (const clear of cleanupRefs.current) await clear?.();
  };
  const flow = useThreeBRecoFlow({
    kind: props.initialKind,
    selectedClient: props.selectedClient,
    baseDir: props.defaultDownloadDir,
    periods: props.selectedPeriods,
    ensurePortalReady: props.ensurePortalReady,
    postStatus: props.postStatus,
    sourcePaths: { gstr1: [], gstr1Pdf: gstr1PdfPaths, gstr2b: gstr2bPaths, gstr3b: gstr3bPaths },
    onTemporarySourcesFinished: cleanup,
  });
  const isGstr1Reco = props.initialKind === "gstr1_vs_3b";
  const isBusy = flow.starting || Boolean(flow.running);
  const ownsTemporarySources = isBusy || Boolean(flow.missing);

  return (
    <section className="purchase-page" data-testid="reconciliation-page">
      <WorkspacePageHeader sectionLabel="Reconciliation" onNavigateBack={props.onNavigateBack} />
      <SharedRecoWorkspace
        downloadIndexClient={props.selectedClient}
        footerAfterCard={2}
        banners={
          <>
            {flow.error ? <div className="purchase-inline-error">{flow.error}</div> : null}
            {flow.result ? <RecoResultNote message={flow.result.result.message} logLines={flow.result.logLines} /> : null}
          </>
        }
        footer={<SharedRecoRunFooter isBusy={isBusy} canRun onRun={() => void flow.launch().catch((error) => flow.setError(error instanceof Error ? error.message : "Reconciliation failed."))} />}
      >
        {!isGstr1Reco ? (
          <ReturnSourceCard title="GSTR 2B">
            <ReturnSourceDataPanel returnType="GSTR2B" selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} disabled={ownsTemporarySources} onTemporaryPathsChange={setGstr2bPaths} onCleanupReady={(clear) => { cleanupRefs.current[0] = clear; }} onError={flow.setError} />
          </ReturnSourceCard>
        ) : null}
        {isGstr1Reco ? (
          <ReturnSourceCard title="GSTR 1 PDF">
            <ReturnSourceDataPanel returnType="GSTR1_PDF" selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} disabled={ownsTemporarySources} onTemporaryPathsChange={setGstr1PdfPaths} onCleanupReady={(clear) => { cleanupRefs.current[1] = clear; }} onError={flow.setError} />
          </ReturnSourceCard>
        ) : null}
          <ReturnSourceCard title="GSTR 3B">
          <ReturnSourceDataPanel returnType="GSTR3B" selectedClient={props.selectedClient} baseDir={props.defaultDownloadDir} periods={props.selectedPeriods} gstr3bPdfOnly={isGstr1Reco} preferSysgenPdf={!isGstr1Reco} disabled={ownsTemporarySources} onTemporaryPathsChange={setGstr3bPaths} onCleanupReady={(clear) => { cleanupRefs.current[2] = clear; }} onError={flow.setError} />
        </ReturnSourceCard>
      </SharedRecoWorkspace>

      {flow.missing ? <WorkflowWaitingContext.Provider value><ConsoMissingModal missingPayload={flow.missing.payload} message={flow.missing.message} onImportFolder={() => void returnImport.start({ missing: flow.missing!.payload, onComplete: flow.rerunAfterImport })} onAction={(action) => void flow.handleMissingAction(action).catch((error) => flow.setError(error instanceof Error ? error.message : "Could not continue reconciliation."))} onClose={() => void flow.handleMissingAction("cancel")} /></WorkflowWaitingContext.Provider> : null}
      {returnImport.review ? <ReturnImportReviewModal review={returnImport.review} selectedIds={returnImport.selectedIds} conflictAction={returnImport.conflictAction} isBusy={returnImport.isBusy} message={returnImport.message} onSelectedIdsChange={returnImport.setSelectedIds} onConflictActionChange={returnImport.setConflictAction} onChooseAnotherFolder={() => void returnImport.chooseAndReview()} onImport={() => void returnImport.execute()} onClose={returnImport.close} /> : null}
      {flow.running ? <PurchaseRecoRunningModal
        title={flow.running.statusUnavailable ? "Could not check reconciliation status" : "Running reconciliation"}
        activityTimeline
        progress={flow.running.progress}
        statusLine={flow.running.statusLine}
        logLines={flow.running.logLines}
        showTimers
        isStopping={flow.running.isStopping}
        onStop={flow.stop}
        onRetryStatus={flow.running.statusUnavailable ? flow.retryStatus : undefined}
      /> : null}
    </section>
  );
}
