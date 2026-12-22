import { useEffect, useRef, useState } from "react";
import { WorkspacePageHeader } from "../../../app/shell/WorkspacePageHeader";
import type { SelectedClient } from "../../clients/records";
import type { BooksRecoUiConfig } from "../booksRecoConfig";
import "../../../styles/purchase-reco-page.css";
import "../../../styles/purchase-reco-buttons.css";
import "../../../styles/purchase-reco-basic.css";
import "../../../styles/purchase-reco-input.css";
import "../../../styles/purchase-modal-shell.css";
import "../../../styles/purchase-advanced-modal.css";
import "../../../styles/purchase-score-tier-tables.css";
import "../../../styles/purchase-settings-fields.css";
import "../../../styles/purchase-preview-tables.css";
import "../../../styles/purchase-modal-responsive.css";
import "../../../styles/purchase-reco-prologue.css";
import "../../../styles/purchase-reco-status.css";
import "../../../styles/purchase-column-mapping.css";
import "../../../styles/purchase-column-mapping-overrides.css";
import { openOutputPath } from "../../../shared/openOutputPath";
import type { ConsoMissingPayload } from "../../overview/consoRecords";
import { ReturnImportReviewModal } from "../../returnImport/ReturnImportReviewModal";
import { useReturnImportFlow } from "../../returnImport/useReturnImportFlow";
import { ReturnSourceDataPanel } from "../../returnImport/ReturnSourceDataPanel";
import { getReturnCoverage } from "../../returnImport/api";
import { PurchaseRecoInputSection } from "./purchase-reco/PurchaseRecoInputSection"; import { Annual8aInputSection } from "./purchase-reco/Annual8aInputSection"; import { useAnnual8aInput } from "./purchase-reco/useAnnual8aInput";
import { SysgenSourceModal } from "./purchase-reco/SysgenSourceModal";
import { PurchaseRecoPrologueModal } from "./purchase-reco/PurchaseRecoPrologueModal";
import { PurchaseRecoScoreWeightsModal } from "./purchase-reco/PurchaseRecoScoreWeightsModal";
import { PurchaseRecoRunningModal, PurchaseRecoSuccessModal, RecoResultNote } from "./purchase-reco/PurchaseRecoStatusModal";
import { PurchaseRecoTallyModal } from "./purchase-reco/PurchaseRecoTallyModal";
import { PurchaseColumnMappingModal } from "./purchase-reco/PurchaseColumnMappingModal";
// OLD reco-local selector retained for rollback:
// import { PurchaseRecoTopbarRange } from "./purchase-reco/PurchaseRecoTopbarRange";
import { SharedRecoSettingsAdvancedModal } from "./reco-settings/SharedRecoSettingsAdvancedModal";
import { SharedRecoSettingsBasicPanel } from "./reco-settings/SharedRecoSettingsBasicPanel";
import { SharedRecoRunFooter, SharedRecoWorkspace } from "./reco-settings/SharedRecoWorkspace";
import { useSharedBooksRecoFlow } from "./reco-settings/useSharedBooksRecoFlow";
import { RecoShareDialog } from "../share/RecoShareDialog"; import { ShareFromWorkbookButton } from "../share/ShareFromWorkbookButton"; import type { ShareSource } from "../share/shareApi"; import { isRemoteBrowser } from "../../../api/runtimeMode";

type BooksRecoPageProps = {
  config: BooksRecoUiConfig;
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  onNavigateBack: () => void;
  selectedPeriods: string[];
  currentMaxMonth: string;
  onPeriodRangeChange: (fromMonth: string, toMonth: string) => void;
  ensurePortalReady: () => Promise<{ state: string; sessionId?: string | null; message: string }>;
  postStatus: (
    category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR",
    message: string,
  ) => void;
};

function normalizedMonthFromCompact(period: string): string {
  return `${period.slice(2, 6)}-${period.slice(0, 2)}`;
}

export function BooksRecoPage({
  config,
  selectedClient,
  defaultDownloadDir,
  onNavigateBack,
  selectedPeriods,
  currentMaxMonth,
  onPeriodRangeChange,
  ensurePortalReady,
  postStatus,
}: BooksRecoPageProps) {
  const [advancedModalOpen, setAdvancedModalOpen] = useState(false); const [settingsModalMode, setSettingsModalMode] = useState<"general" | "algo">("algo");
  const [scoreWeightsOpen, setScoreWeightsOpen] = useState(false);
  const [shareSource, setShareSource] = useState<ShareSource | null>(null); const canShare = config.recoKind === "purchase_vs_2b" && !isRemoteBrowser() && Boolean(selectedClient.gstinFolder);
  const [tallyModalOpen, setTallyModalOpen] = useState(false);
  const [gstr1OverridePaths, setGstr1OverridePaths] = useState<string[]>([]);
  const [gstr2bOverridePaths, setGstr2bOverridePaths] = useState<string[]>([]);
  const [gstr3bOverridePaths, setGstr3bOverridePaths] = useState<string[]>([]);
  const [sysgenModalOpen, setSysgenModalOpen] = useState(false);
  const [sysgenAvailableCount, setSysgenAvailableCount] = useState(0);
  const validationRef = useRef<boolean | null>(null);
  const gstr1CleanupRef = useRef<(() => Promise<void>) | null>(null);
  const gstr2bCleanupRef = useRef<(() => Promise<void>) | null>(null);
  const gstr3bCleanupRef = useRef<(() => Promise<void>) | null>(null);
  const returnImport = useReturnImportFlow(selectedClient, defaultDownloadDir);
  const annual8a = useAnnual8aInput(defaultDownloadDir, selectedClient.gstinFolder ?? "", selectedPeriods, config.recoKind === "gstr8a_vs_2b");
  const flow = useSharedBooksRecoFlow({
    config,
    defaultDownloadDir,
    selectedClient,
    pushStatus: postStatus,
    selectedPeriodList: selectedPeriods,
    currentMaxMonth,
    onPeriodRangeChange,
    ensurePortalReady,
    gstr1Paths: gstr1OverridePaths,
    gstr2bPaths: gstr2bOverridePaths,
    gstr3bPaths: gstr3bOverridePaths, annual8aPaths: annual8a.files.map((file) => file.path),
    onTemporarySourcesFinished: async () => {
      if (gstr1OverridePaths.length) await gstr1CleanupRef.current?.();
      if (gstr2bOverridePaths.length) await gstr2bCleanupRef.current?.();
      if (gstr3bOverridePaths.length) await gstr3bCleanupRef.current?.(); if (config.recoKind === "gstr8a_vs_2b") await annual8a.clearTemporary();
    },
  });
  const ownsTemporarySources = Boolean(flow.runningState || flow.reviewJobId); annual8a.setRunning(ownsTemporarySources); const flowRef = useRef(flow);
  flowRef.current = flow;

  const sysgenValidationEnabled = flow.draft?.purchase_sysgen_validation_source === "sysgen_gstr3b";

  function persistSysgenValidation(enabled: boolean) {
    void flow.persistSettings({ ...flow.readEffectiveSettings(), purchase_sysgen_validation_source: enabled ? "sysgen_gstr3b" : "none" }, false).catch((error) => {
      flow.setPageError(error instanceof Error ? error.message : "Failed to save validation setting.");
    });
  }

  useEffect(() => {
    if (flow.isLoading || !flow.draft || (config.recoKind !== "purchase_vs_2b" && config.recoKind !== "gstr8a_vs_2b") || !selectedClient.gstinFolder || selectedPeriods.length === 0) return;
    const wasEnabled = validationRef.current;
    validationRef.current = sysgenValidationEnabled;
    if (!sysgenValidationEnabled) {
      setSysgenModalOpen(false);
      if (wasEnabled === true) persistSysgenValidation(false);
      return;
    }
    const controller = new AbortController();
    void getReturnCoverage({
      baseDir: defaultDownloadDir,
      gstinFolder: selectedClient.gstinFolder,
      periods: selectedPeriods,
      returnType: "GSTR3B",
      requireSysgenPdf: true,
      signal: controller.signal,
    }).then((coverage) => {
      if (controller.signal.aborted) return;
      setSysgenAvailableCount(coverage.available);
      if (coverage.available < coverage.total) setSysgenModalOpen(true);
      if (wasEnabled === false && coverage.available === coverage.total) {
        persistSysgenValidation(true);
      }
    }).catch((error) => {
      if (!controller.signal.aborted) flowRef.current.setPageError(error instanceof Error ? error.message : "Could not check SysGen GSTR 3B downloads.");
    });
    return () => controller.abort();
  }, [config.recoKind, defaultDownloadDir, selectedClient.gstinFolder, selectedPeriods, sysgenValidationEnabled, flow.isLoading, Boolean(flow.draft)]);

  function disableSysgenValidation() {
    flow.updateDraft("purchase_sysgen_validation_source", "none");
    setSysgenModalOpen(false);
    persistSysgenValidation(false);
  }

  async function finishSysgenModal() {
    try {
      const coverage = await getReturnCoverage({
        baseDir: defaultDownloadDir,
        gstinFolder: selectedClient.gstinFolder || "",
        periods: selectedPeriods,
        returnType: "GSTR3B",
        requireSysgenPdf: true,
      });
      if (coverage.available === 0 && gstr3bOverridePaths.length === 0) {
        disableSysgenValidation();
        return;
      }
      setSysgenAvailableCount(coverage.available);
      setSysgenModalOpen(false);
      persistSysgenValidation(true);
    } catch (error) {
      flow.setPageError(error instanceof Error ? error.message : "Could not check SysGen GSTR 3B downloads.");
    }
  }

  /*
   * OLD reco-local period initialization disabled in favour of the shared
   * workspace date range. Keep until the unified selector is proven stable.
   */

  function buildRecoMissingImportPayload(): ConsoMissingPayload {
    const plan = flow.prologueState?.missing_period_plan;
    const payload = plan?.payload;
    if (payload && Object.keys(payload).length > 0) {
      return payload as ConsoMissingPayload;
    }
    const label = config.missingDownloadReturnType === "GSTR1" ? "GSTR1 ZIP" : "GSTR2B JSON";
    return { [label]: plan?.periods ?? [] } as ConsoMissingPayload;
  }

  return (
    <section className="purchase-page">
      <WorkspacePageHeader sectionLabel="Reconciliation" onNavigateBack={onNavigateBack} />
      {/* OLD reco-local topbar selector disabled; the workspace topbar now owns the range.
      {flow.setup ? (
        <PurchaseRecoTopbarRange
          hostId="workspace-topbar-period-slot"
          periodRows={flow.setup.periodRows}
          selectedPeriods={flow.selectedPeriods}
          onSelectionChange={(nextSelection) => {
            flow.setPageError("");
            flow.setSelectedPeriods(nextSelection);
          }}
          onErrorChange={flow.setPageError}
        />
      ) : null} */}
      {flow.setup?.effectiveSettings && flow.draft ? (
        <SharedRecoWorkspace
          downloadIndexClient={selectedClient}
          footerAfterCard={(config.recoKind === "purchase_vs_2b" || config.recoKind === "gstr8a_vs_2b" || config.recoKind === "sales_vs_gstr1" ? 1 : 0) + 1 + flow.setup.uiSchema.basicSections.filter((section) => section.kind === "field_group").length}
          banners={
            <>
              {flow.pageError ? <div className="purchase-inline-error">{flow.pageError}</div> : null}
              {flow.successResult?.dismissed ? <RecoResultNote message={flow.pageNote || flow.successResult.result.message} logLines={flow.successResult.logLines} /> : flow.pageNote ? <div className="purchase-inline-note">{flow.pageNote}</div> : null}
              {!selectedClient.gstinFolder ? <div className="purchase-inline-error">This client does not have a detected GSTIN folder in Downloads yet.</div> : null}
            </>
          }
          footer={<>{canShare ? <ShareFromWorkbookButton disabled={Boolean(flow.runningState)} onFile={(file) => setShareSource({ file })} /> : null}
            <SharedRecoRunFooter
              isBusy={Boolean(flow.runningState)}
              canRun={(config.recoKind === "gstr8a_vs_2b" ? annual8a.files.length > 0 && annual8a.confirmed : Boolean(flow.purchaseFile?.storedPath || flow.tallyState.importRef)) && flow.selectedPeriodList.length > 0 && flow.purchaseMapping.canRun}
              onRun={() => {
                void Promise.resolve()
                  .then(() => flow.runReco(flow.readEffectiveSettings()))
                  .catch((error) => flow.setPageError(error instanceof Error ? error.message : config.runErrorText));
              }}
            /></>
          }
        >
          {config.recoKind === "purchase_vs_2b" || config.recoKind === "gstr8a_vs_2b" ? (
            <div className="preco-basic__column">
              <section className="preco-basic__section ui-section-card">
                <div className="preco-basic__section-header ui-section-header"><h3>GSTR 2B</h3></div>
                <ReturnSourceDataPanel returnType="GSTR2B" selectedClient={selectedClient} baseDir={defaultDownloadDir} periods={selectedPeriods} disabled={ownsTemporarySources} onTemporaryPathsChange={setGstr2bOverridePaths} onCleanupReady={(cleanup) => { gstr2bCleanupRef.current = cleanup; }} onError={flow.setPageError} />
              </section>
            </div>
          ) : null}
          {config.recoKind === "sales_vs_gstr1" ? (
            <div className="preco-basic__column">
              <section className="preco-basic__section ui-section-card">
                <div className="preco-basic__section-header ui-section-header"><h3>GSTR 1</h3></div>
                <ReturnSourceDataPanel returnType="GSTR1" selectedClient={selectedClient} baseDir={defaultDownloadDir} periods={selectedPeriods} disabled={ownsTemporarySources} onTemporaryPathsChange={setGstr1OverridePaths} onCleanupReady={(cleanup) => { gstr1CleanupRef.current = cleanup; }} onError={flow.setPageError} />
              </section>
            </div>
          ) : null}
          <div className="preco-basic__column">
            {config.recoKind === "gstr8a_vs_2b" ? <Annual8aInputSection input={annual8a} isBusy={Boolean(flow.runningState)} onError={(message) => { flow.setPageError(message); if (message) postStatus("GENERAL_ERROR", message); }} /> : <PurchaseRecoInputSection
              config={config}
              purchaseFile={flow.purchaseFile}
              isBusy={Boolean(flow.runningState)}
              statusText={flow.sourceSummary || config.inputStatusPlaceholder}
              onBrowsePurchaseFile={flow.handleBrowsePurchaseFile}
              onSelectExistingPurchasePath={flow.handleSelectExistingPurchasePath}
              onUploadPurchaseFile={flow.handleUploadPurchaseFile}
              onCreateTemplate={async () => {
                const created = await flow.handleCreatePurchaseTemplate();
                await openOutputPath(created.storedPath, defaultDownloadDir).catch(() => undefined);
              }}
              onClearPurchaseFile={flow.handleClearPurchaseFile}
              onOpenTally={() => setTallyModalOpen(true)}
              onError={(message) => { flow.setPageError(message); if (message) postStatus("GENERAL_ERROR", message); }}
              tallyButtonLabel={flow.tallyState.rowCount > 0 ? `${config.tallyButtonLabel} (${flow.tallyState.rowCount})` : config.tallyButtonLabel}
              columnMapping={flow.purchaseMapping}
            />}
          </div>
          <SharedRecoSettingsBasicPanel
            sections={flow.setup.uiSchema.basicSections}
            draft={flow.draft}
            isBusy={Boolean(flow.runningState)}
            onUpdateDraft={flow.updateDraft}
            onUpdateBinding={flow.updateBinding}
            onOpenAdvanced={() => { setSettingsModalMode("algo"); setAdvancedModalOpen(true); }} onOpenGeneral={() => { setSettingsModalMode("general"); setAdvancedModalOpen(true); }}
            onCommitSettings={() => {
              window.setTimeout(() => {
                void flow.persistSettings(flow.readEffectiveSettings(), false).catch((error) => {
                  flow.setPageError(error instanceof Error ? error.message : "Failed to save settings.");
                });
              }, 0);
            }}
          />
        </SharedRecoWorkspace>
      ) : (
        <div className="purchase-page__layout">
          {flow.pageError ? <div className="purchase-inline-error">{flow.pageError}</div> : null}
          {flow.successResult?.dismissed ? <RecoResultNote message={flow.pageNote || flow.successResult.result.message} logLines={flow.successResult.logLines} /> : flow.pageNote ? <div className="purchase-inline-note">{flow.pageNote}</div> : null}
          {!selectedClient.gstinFolder ? <div className="purchase-inline-error">This client does not have a detected GSTIN folder in Downloads yet.</div> : null}
          <div className="purchase-inline-note">
            {flow.isLoading ? `Loading ${config.pageTitle.toLowerCase()} setup...` : "Basic configuration is unavailable right now."}
          </div>
        </div>
      )}

      {config.tallyEnabled && tallyModalOpen ? (
        <PurchaseRecoTallyModal
          tallyState={flow.tallyState}
          onFileError={(message) => { if (message) postStatus("GENERAL_ERROR", message); }}
          isBusy={Boolean(flow.runningState)}
          onClose={() => setTallyModalOpen(false)}
          onBrowseTallyFile={flow.handleBrowseTallyFile}
          onSelectExistingTallyPath={flow.handleSelectExistingTallyPath}
          onUploadTallyFile={flow.handleUploadTallyFile}
          onSetTallySheet={flow.handleSetTallySheet}
          onClearTallyFile={flow.handleClearTallyFile}
          onSetIgnoreReverseCharge={flow.handleSetIgnoreReverseCharge}
          onImportTally={async () => {
            await flow.handleImportTally();
            setTallyModalOpen(false);
          }}
        />
      ) : null}
      {flow.purchaseMapping.open ? <PurchaseColumnMappingModal inspection={flow.purchaseMapping.inspection} error={flow.purchaseMapping.error} loading={flow.purchaseMapping.loading} onClose={flow.purchaseMapping.closeModal} onClearError={flow.purchaseMapping.clearError} onPreview={flow.purchaseMapping.preview} onRefreshHeaderRow={flow.purchaseMapping.refreshHeaderRow} onRefreshSheet={flow.purchaseMapping.refreshSheet} onApply={flow.purchaseMapping.apply} /> : null}

      {sysgenModalOpen && sysgenValidationEnabled && !flow.isLoading ? (
        <SysgenSourceModal
          onCancelValidation={disableSysgenValidation}
          onUseAvailableFiles={() => void finishSysgenModal()}
          useAvailableLabel={sysgenAvailableCount > 0 || gstr3bOverridePaths.length > 0 ? "Use available files" : "Continue without validation"}
        >
          <ReturnSourceDataPanel returnType="GSTR3B" preferSysgenPdf gstr3bPdfOnly selectedClient={selectedClient} baseDir={defaultDownloadDir} periods={selectedPeriods} disabled={ownsTemporarySources} onTemporaryPathsChange={setGstr3bOverridePaths} onCleanupReady={(cleanup) => { gstr3bCleanupRef.current = cleanup; }} onError={flow.setPageError} />
        </SysgenSourceModal>
      ) : null}

      {advancedModalOpen && flow.draft && flow.setup ? (
        <SharedRecoSettingsAdvancedModal
          draft={flow.draft}
          sections={flow.setup.uiSchema.advancedSections} generalSections={flow.setup.uiSchema.basicSections} mode={settingsModalMode}
          isBusy={Boolean(flow.runningState)}
          onClose={() => setAdvancedModalOpen(false)}
          onUpdateDraft={flow.updateDraft}
          onOpenScoreWeights={() => setScoreWeightsOpen(true)}
          onSaveAndClose={async () => {
            await flow.persistSettings(flow.readEffectiveSettings(), true);
            setAdvancedModalOpen(false);
          }}
          onSaveAndRun={async () => {
            const nextSettings = flow.readEffectiveSettings();
            await flow.persistSettings(nextSettings, true);
            await flow.runReco(nextSettings);
            if (!flow.prologueState) {
              setAdvancedModalOpen(false);
            }
          }}
          onRun={async () => {
            await flow.runReco(flow.readEffectiveSettings());
            if (!flow.prologueState) {
              setAdvancedModalOpen(false);
            }
          }}
        />
      ) : null}

      {scoreWeightsOpen && flow.setup ? (
        <PurchaseRecoScoreWeightsModal scoreWeights={flow.setup.scoreWeights} onClose={() => setScoreWeightsOpen(false)} />
      ) : null}

      {flow.prologueState ? (
        <PurchaseRecoPrologueModal
          key={flow.prologueState.review_session_id}
          config={config}
          reviewState={flow.prologueState}
          restoredPhases={flow.restoredPhases}
          isBusy={Boolean(flow.runningState)}
          onClose={() => void flow.cancelReview().catch((error: Error) => flow.setPageError(error.message))}
          onContinue={async (reviewState) => {
            flow.setPageError("");
            await (flow.reviewJobId ? flow.continueReview(reviewState) : flow.runReco(flow.readEffectiveSettings(), reviewState, Boolean(reviewState.allow_missing_periods)));
          }}
          onDownloadMissing={async () => {
            flow.setPageError("");
            try {
              await flow.handleDownloadMissing();
              await (flow.reviewJobId ? flow.continueReview(undefined, true) : flow.runReco(flow.readEffectiveSettings()));
            } catch (error) {
              flow.setPageError(error instanceof Error ? error.message : config.runErrorText);
              throw error;
            }
          }}
          downloadMissingDisabledReason={
            flow.prologueState.missing_period_plan?.periods?.some(
              (period) => normalizedMonthFromCompact(period) > currentMaxMonth,
            )
              ? "Future periods cannot be downloaded from the GST portal yet. Import the available return files from a folder."
              : ""
          }
          onImportMissingFolder={async (draft) => {
            flow.setPageError("");
            await returnImport.start({
              missing: buildRecoMissingImportPayload(),
              onComplete: async () => {
                await (flow.reviewJobId ? flow.continueReview(undefined, true, draft) : flow.runReco(flow.readEffectiveSettings()));
              },
            });
          }}
        />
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

      {flow.runningState ? <PurchaseRecoRunningModal title={flow.runningState.title} activityTimeline progress={flow.runningState.progress} statusLine={flow.runningState.statusLine} logLines={flow.runningState.logLines} showTimers isStopping={flow.isStoppingReco} stopDisabled={flow.runningState.stopDisabled} onStop={flow.stopReco} /> : null}
      {flow.successResult && !flow.successResult.dismissed && !shareSource ? (
        <PurchaseRecoSuccessModal
          config={config}
          {...flow.successResult}
          onShare={canShare && flow.successResult.jobId ? () => setShareSource({ jobId: flow.successResult!.jobId! }) : undefined}
          onClose={() => flow.setSuccessResult(current => current && { ...current, dismissed: true })}
          onOpenFile={() => flow.handleOpenFile()}
          onOpenFolder={() => flow.handleOpenFolder()}
        />
      ) : null}
      {shareSource && selectedClient.gstinFolder ? <RecoShareDialog source={shareSource} gstinFolder={selectedClient.gstinFolder} baseDir={defaultDownloadDir} clientId={selectedClient.clientId} onClose={() => setShareSource(null)} /> : null}
    </section>
  );
}
