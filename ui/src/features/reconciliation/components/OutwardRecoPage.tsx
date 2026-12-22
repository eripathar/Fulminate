import { OutwardFileChoices } from "./outward-reco/OutwardFileChoices";
import { ImportMonthDialog, type ImportMonthRequest } from "./outward-reco/ImportMonthDialog";
import { useCallback, useEffect, useRef, useState } from "react";
import { WorkspacePageHeader } from "../../../app/shell/WorkspacePageHeader";
import type { SelectedClient } from "../../clients/records";
import { BOOKS_RECO_UI_CONFIG } from "../booksRecoConfig";
import { getDownloadJob, startMissingPortalDownload } from "../booksRecoApi";
import { continueRecoReview, getRecoJob, startRecoJob, stopRecoJob } from "../api";
import { useRemoteRecoRecovery, useWaitingRecoRun } from "../../../api/useRemoteRecoRecovery";
import { isRemoteBrowser } from "../../../api/runtimeMode";
import { createEwbTemplate, fetchOutwardSetup, selectOutwardSource, uploadOutwardSource, type OutwardSourceFile, type OutwardSetup } from "../outwardRecoApi";
import type { RecoRunRequest } from "../records";
import { makeRecoCompletion, type RecoCompletion } from "../recoCompletion";
import { pickRecoSourceFiles } from "../../../lib/native";
import { openOutputFolder, openOutputPath } from "../../../shared/openOutputPath";
import { ReturnImportReviewModal } from "../../returnImport/ReturnImportReviewModal";
import { useReturnImportFlow } from "../../returnImport/useReturnImportFlow";
import { PurchaseRecoInputSection } from "./purchase-reco/PurchaseRecoInputSection";
import { PurchaseRecoPrologueModal } from "./purchase-reco/PurchaseRecoPrologueModal";
import { PurchaseRecoScoreWeightsModal } from "./purchase-reco/PurchaseRecoScoreWeightsModal";
import { PurchaseRecoRunningModal, PurchaseRecoSuccessModal, RecoResultNote } from "./purchase-reco/PurchaseRecoStatusModal";
import { PurchaseRecoTallyModal } from "./purchase-reco/PurchaseRecoTallyModal";
// OLD reco-local selector retained for rollback:
// import { PurchaseRecoTopbarRange } from "./purchase-reco/PurchaseRecoTopbarRange";
import type { TallyState } from "./purchase-reco/purchaseRecoFlowTypes";
import { useBooksRecoInputActions } from "./purchase-reco/useBooksRecoInputActions";
import { RecoSettingsBasicSections } from "./reco-settings/RecoSettingsRenderer";
import { SharedRecoSettingsAdvancedModal } from "./reco-settings/SharedRecoSettingsAdvancedModal";
import { SharedRecoRunFooter, SharedRecoWorkspace } from "./reco-settings/SharedRecoWorkspace";
import { useSharedRecoSettings } from "./reco-settings/useSharedRecoSettings";
import { OutwardSourcePanel } from "./outward-reco/OutwardSourcePanel";
import { ReturnSourceDataPanel } from "../../returnImport/ReturnSourceDataPanel";
import type { PurchaseReviewState, UploadedInputFile } from "../purchaseRecoRecords";
import { ApiError } from "../../../api/client";
import { restoreCompatibleReviewDecisions } from "../restoreReviewDecisions";
import "../../../styles/outward-reco.css";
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

type Props = {
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  onNavigateBack: () => void;
  postStatus: (category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR", message: string) => void;
  ensurePortalReady: () => Promise<{ state: string; sessionId?: string | null; message: string }>;
  selectedPeriods: string[];
  currentMaxMonth: string;
  onPeriodRangeChange: (fromMonth: string, toMonth: string) => void;
};

const salesConfig = BOOKS_RECO_UI_CONFIG.sales_vs_gstr1;
const EMPTY_TALLY: TallyState = {
  b2bFile: null, b2bSheet: "", cdnFile: null, cdnSheet: "", ignoreReverseCharge: true,
  summary: "", warning: "", rowCount: 0, importRef: "",
};

function normalizedMonthFromCompact(period: string): string {
  return `${period.slice(2, 6)}-${period.slice(0, 2)}`;
}

export function OutwardRecoPage({
  selectedClient,
  defaultDownloadDir,
  onNavigateBack,
  postStatus,
  ensurePortalReady,
  selectedPeriods,
  currentMaxMonth,
  onPeriodRangeChange,
}: Props) {
  const [importMonthRequest, setImportMonthRequest] = useState<ImportMonthRequest | null>(null);
  const [sourceSetup, setSourceSetup] = useState<OutwardSetup | null>(null);
  const gstinFolder = selectedClient.gstinFolder;
  const settings = useSharedRecoSettings({ recoKind: "outward_vs_ewb_einv", defaultDownloadDir, gstinFolder });
  const [baseKind, setBaseKind] = useState<"gstr1" | "books">("gstr1");
  const [ewbEnabled, setEwbEnabled] = useState(true);
  const [einvEnabled, setEinvEnabled] = useState(false);
  const [ewbSourceKind, setEwbSourceKind] = useState<"gst_portal" | "ewaybill_portal">("gst_portal");
  const [gstPortalFiles, setGstPortalFiles] = useState<OutwardSourceFile[]>([]);
  const [gstr1OverridePaths, setGstr1OverridePaths] = useState<string[]>([]);
  const gstr1CleanupRef = useRef<(() => Promise<void>) | null>(null);
  const [ewaybillPortalFiles, setEwaybillPortalFiles] = useState<OutwardSourceFile[]>([]);
  const [einvFiles, setEinvFiles] = useState<OutwardSourceFile[]>([]);
  const [salesFile, setSalesFile] = useState<UploadedInputFile | null>(null);
  const [tallyState, setTallyState] = useState<TallyState>(EMPTY_TALLY);
  const [activeInputMode, setActiveInputMode] = useState<"purchase_file" | "tally" | null>(null);
  const [pageError, setPageError] = useState("");
  const [pageNote, setPageNote] = useState("");
  const [advancedOpen, setAdvancedOpen] = useState(false); const [settingsModalMode, setSettingsModalMode] = useState<"general" | "algo">("algo");
  const [scoreWeightsOpen, setScoreWeightsOpen] = useState(false);
  const [tallyOpen, setTallyOpen] = useState(false);
  const [running, setRunning] = useState<{ jobId: string; title: string; statusLine: string; logLines?: string[]; progress?: import("../../../shared/workflowProgress").WorkflowProgress | null } | null>(null);
  const [reviewJobId, setReviewJobId] = useState<string | null>(null);
  const [isStopping, setIsStopping] = useState(false);
  const [success, setSuccess] = useState<RecoCompletion | null>(null);
  const [prologue, setPrologue] = useState<PurchaseReviewState | null>(null);
  const returnImport = useReturnImportFlow(selectedClient, defaultDownloadDir);
  const updateSelectedPeriods = useCallback((updater: (current: Record<string, boolean>) => Record<string, boolean>) => {
    const current = Object.fromEntries(selectedPeriods.map((period) => [period, true]));
    const periods = Object.entries(updater(current))
      .filter(([, selected]) => selected)
      .map(([period]) => period)
      .sort((left, right) => normalizedMonthFromCompact(left).localeCompare(normalizedMonthFromCompact(right)));
    if (periods.length > 0) {
      onPeriodRangeChange(
        normalizedMonthFromCompact(periods[0]),
        normalizedMonthFromCompact(periods[periods.length - 1]),
      );
    }
  }, [onPeriodRangeChange, selectedPeriods]);

  const inputActions = useBooksRecoInputActions({
    config: salesConfig,
    defaultDownloadDir,
    gstinFolder,
    activeInputMode,
    setActiveInputMode,
    setPageNote,
    pushStatus: postStatus,
    setPurchaseFile: setSalesFile,
    setPurchaseStatusText: () => undefined,
    setSelectedPeriods: updateSelectedPeriods,
    setTallyState,
    tallyState,
  });

  useEffect(() => {
    if (!gstinFolder) return;
    void fetchOutwardSetup(defaultDownloadDir, gstinFolder).then((setup) => {
      setSourceSetup(setup);
      const overlapping = new Set(setup.fileChoices.flatMap((choice) => choice.paths));
      setGstPortalFiles(setup.gstPortalEwb.filter((file) => !overlapping.has(file.path)));
      setEwaybillPortalFiles(setup.ewaybillPortalEwb.filter((file) => !overlapping.has(file.path)));
      setEinvFiles(setup.einvoice.filter((file) => !overlapping.has(file.path)));
    }).catch((error) => setPageError(error instanceof Error ? error.message : "Could not discover outward sources."));
  }, [defaultDownloadDir, gstinFolder]);

  useEffect(() => {
    if (baseKind === "books" && gstr1OverridePaths.length) {
      void gstr1CleanupRef.current?.();
    }
  }, [baseKind, gstr1OverridePaths.length]);

  /*
   * OLD reco-local period initialization disabled in favour of the shared
   * workspace date range. Keep until the unified selector is proven stable.
   */
  const periods = selectedPeriods;
  const activeEwbFiles = ewbSourceKind === "gst_portal" ? gstPortalFiles : ewaybillPortalFiles;
  const activeChoices = sourceSetup?.fileChoices.filter((choice) => (!choice.period || periods.includes(choice.period)) && choice.source === (ewbSourceKind === "gst_portal" ? "gst_portal_ewb" : "ewaybill_portal_ewb")) ?? [];
  const hasUnchosenFiles = activeChoices.some((choice) => !activeEwbFiles.some((file) => choice.paths.includes(file.path)));
  const canRun = !hasUnchosenFiles && periods.length > 0
    && (baseKind === "gstr1" || Boolean(salesFile || tallyState.importRef))
    && ewbEnabled && activeEwbFiles.length > 0;

  async function addPaths(kind: "ewb" | "einv", paths: string[]) {
    for (const path of paths) {
      const current = kind === "einv" ? einvFiles : activeEwbFiles;
      const response = await selectOutwardSource({ path, kind, existingHashes: current.map((file) => file.sha256) });
      if (response.notice) setPageNote(response.notice);
      if (response.file) addFile(kind, response.file);
    }
  }

  function addFile(kind: "ewb" | "einv", file: OutwardSourceFile) {
    const append = (current: OutwardSourceFile[]) => current.some((item) => item.sha256 === file.sha256) ? current : [...current, file];
    if (kind === "einv") {
      setEinvFiles(append);
      return;
    }
    const targetKind = resolveEwbSourceKind(file);
    if (!targetKind) {
      return;
    }
    if (targetKind === "gst_portal") setGstPortalFiles(append);
    else setEwaybillPortalFiles(append);
    setEwbSourceKind(targetKind);
  }

  function resolveEwbSourceKind(file: OutwardSourceFile): "gst_portal" | "ewaybill_portal" | "" {
    if (file.detectedSourceKind !== "ewaybill_portal" || ewbSourceKind === "ewaybill_portal") {
      return ewbSourceKind;
    }
    const proceed = window.confirm(
      `Chosen source: EWB data from GST Portal\nUploaded data: EWB data from EWB Portal\n\nDo you wish to proceed using ${file.fileName} as EWB Portal data?`,
    );
    return proceed ? "ewaybill_portal" : "";
  }

  async function run(allowMissingPeriods = false, reviewState?: PurchaseReviewState) {
    if (!settings.setup || !settings.draft || !gstinFolder || hasUnchosenFiles) return;
    setSuccess(null);
    setPageError("");
    const effective = settings.readEffectiveSettings();
    await settings.persistSettings(effective, advancedOpen);
    const startPayload: RecoRunRequest = {
      recoKind: "outward_vs_ewb_einv",
      baseDir: defaultDownloadDir,
      gstinFolder,
      fy: settings.setup.defaultFy,
      periods,
      baseSourceKind: baseKind,
      gstr1Paths: baseKind === "gstr1" ? gstr1OverridePaths : [],
      purchaseRegisterPath: baseKind === "books" && activeInputMode !== "tally" ? salesFile?.storedPath : undefined,
      purchaseImportRef: baseKind === "books" && activeInputMode === "tally" ? tallyState.importRef : undefined,
      ewbSourceKind,
      ewbPaths: ewbEnabled ? activeEwbFiles.map((file) => file.path) : [],
      einvPaths: [],
      algoConfig: effective,
      taxableTolerance: Number(effective.pass1_taxable_probable_tol),
      dateToleranceDays: Number(effective.pass1_date_probable_tol_days),
      fuzzyThreshold: Number(effective.pass1_doc_number_probable_percent) / 100,
      allowMissingPeriods,
      reviewState,
    };
    let job;
    let expiredReview: PurchaseReviewState | null = null;
    try {
      job = await startRecoJob(startPayload);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        throw new Error("Source changed; reprepare required. Your previous decisions were not applied.");
      }
      if (!(error instanceof ApiError) || error.status !== 410 || !reviewState) throw error;
      expiredReview = reviewState;
      setRunning({ jobId: "", title: "Outward Reconciliation", statusLine: "Review expired. Preparing it again..." });
      job = await startRecoJob({ ...startPayload, reviewState: undefined });
    }
    await trackJob(job.jobId, expiredReview);
  }

  async function trackJob(jobId: string, expiredReview: PurchaseReviewState | null = null) {
    setRunning({ jobId, title: "Outward Reconciliation", statusLine: "Checking reconciliation status..." });
    for (;;) {
      const status = await getRecoJob(jobId);
      setRunning((current) => current ? { ...current, statusLine: status.lastMessage || status.message, logLines: status.messages, progress: status.progress } : current);
      if (status.status === "running" || status.status === "stopping") {
        await new Promise((resolve) => window.setTimeout(resolve, 700));
        continue;
      }
      if (status.status === "done" && status.data?.status === "success") {
        setRunning((current) => current ? { ...current, statusLine: status.lastMessage.startsWith("Completed") ? status.lastMessage : "Completed" } : current);
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
      }
      setRunning(null);
      setIsStopping(false);
      if (status.status === "stopped") { await gstr1CleanupRef.current?.(); return; }
      if (status.status === "awaiting_input" && status.data?.data?.reviewState) {
        if (!isRemoteBrowser()) setReviewJobId(jobId);
        const prepared = status.data.data.reviewState as PurchaseReviewState;
        if (expiredReview) {
          const restored = restoreCompatibleReviewDecisions(expiredReview, prepared);
          setPrologue(restored.reviewState);
          setPageNote(restored.resetPhases.length
            ? `Review expired. Decisions were reset for changed phases: ${restored.resetPhases.join(", ")}.`
            : "Review expired and compatible decisions were retained.");
        } else {
          setPrologue(prepared);
        }
        return;
      }
      if (status.status === "done" && status.data) {
        setSuccess(makeRecoCompletion(status, status.data));
        postStatus("CONSO_PROGRESS", status.data.message);
        if (gstr1OverridePaths.length) await gstr1CleanupRef.current?.();
        return;
      }
      if (gstr1OverridePaths.length) await gstr1CleanupRef.current?.();
      throw new Error(status.errors[0] || status.message || "Outward reconciliation failed.");
    }
  }

  useRemoteRecoRecovery(selectedClient.clientId, "outward_vs_ewb_einv", trackJob, setPageError);
  useWaitingRecoRun(reviewJobId, () => { setReviewJobId(null); setPrologue(null); void gstr1CleanupRef.current?.(); });

  async function continueReview(review?: PurchaseReviewState) {
    if (!reviewJobId) { setPrologue(null); await run(Boolean(review?.allow_missing_periods), review); return; }
    const jobId = await continueRecoReview(reviewJobId, review ?? {}, Boolean(review?.allow_missing_periods), !review);
    setReviewJobId(null);
    setPrologue(null);
    await trackJob(jobId);
  }

  async function cancelReview() {
    if (reviewJobId) await stopRecoJob(reviewJobId);
    setReviewJobId(null);
    setPrologue(null);
  }

  const settingsSections = settings.setup?.uiSchema.basicSections ?? [];
  const toleranceSections = settingsSections.filter((section) => section.id === "probable_tolerances");
  const exportSections = settingsSections.filter((section) => section.id !== "probable_tolerances");

  return (
    <section className="purchase-page outward-reco-page">
      <WorkspacePageHeader sectionLabel="Reconciliation" onNavigateBack={onNavigateBack} />
      {/* OLD reco-local PurchaseRecoTopbarRange disabled; workspace topbar owns dates. */}
      {settings.setup && settings.draft ? (
        <SharedRecoWorkspace
          downloadIndexClient={selectedClient}
          footerAfterCard={2 + [...toleranceSections, ...exportSections].filter((section) => section.kind === "field_group").length}
          banners={<>{pageError || settings.pageError ? <div className="purchase-inline-error">{pageError || settings.pageError}</div> : null}{pageNote ? <div className="purchase-inline-note">{pageNote}</div> : null}{success?.dismissed && success.logLines.length > 0 ? <RecoResultNote message={success.result.message} logLines={success.logLines} /> : null}</>}
          footer={<SharedRecoRunFooter isBusy={Boolean(running)} canRun={canRun} onRun={() => void run().catch((error) => setPageError(error instanceof Error ? error.message : "Reco failed."))} />}
        >
          <div className="preco-basic__column">
            <section className="preco-basic__section ui-section-card">
              <div className="preco-basic__section-header ui-section-header"><h3>Source data</h3></div>
              <div className="outward-base-choice" role="radiogroup" aria-label="Outward base source">
                <label className="purchase-radio">
                  <input type="radio" checked={baseKind === "gstr1"} onChange={() => setBaseKind("gstr1")} />
                  <span>GSTR 1</span>
                </label>
                <label className="purchase-radio">
                  <input type="radio" checked={baseKind === "books"} onChange={() => setBaseKind("books")} />
                  <span>Sales Register</span>
                </label>
              </div>
              {baseKind === "books" ? <PurchaseRecoInputSection config={salesConfig} purchaseFile={salesFile} isBusy={Boolean(running)} statusText={salesFile ? "Ready" : "Awaiting input..."} onBrowsePurchaseFile={inputActions.handleBrowsePurchaseFile} onSelectExistingPurchasePath={inputActions.handleSelectExistingPurchasePath} onUploadPurchaseFile={inputActions.handleUploadPurchaseFile} onCreateTemplate={inputActions.handleCreatePurchaseTemplate} onClearPurchaseFile={inputActions.handleClearPurchaseFile} onOpenTally={() => setTallyOpen(true)} onError={(message) => { setPageError(message); if (message) postStatus("GENERAL_ERROR", message); }} tallyButtonLabel={tallyState.rowCount ? `Import from Tally (${tallyState.rowCount})` : "Import from Tally"} /> : (
                <ReturnSourceDataPanel returnType="GSTR1" selectedClient={selectedClient} baseDir={defaultDownloadDir} periods={periods} disabled={Boolean(running || reviewJobId)} onTemporaryPathsChange={setGstr1OverridePaths} onCleanupReady={(cleanup) => { gstr1CleanupRef.current = cleanup; }} onError={setPageError} />
              )}
            </section>
          </div>
          <div className="preco-basic__column"><OutwardFileChoices choices={activeChoices} files={(ewbSourceKind === "gst_portal" ? sourceSetup?.gstPortalEwb : sourceSetup?.ewaybillPortalEwb) ?? []} selected={activeEwbFiles} disabled={Boolean(running)} onChange={(file, checked) => { const update = ewbSourceKind === "gst_portal" ? setGstPortalFiles : setEwaybillPortalFiles; update((current) => checked ? [...current.filter((item) => item.path !== file.path), file] : current.filter((item) => item.path !== file.path)); }} /><OutwardSourcePanel ewbEnabled={ewbEnabled} einvEnabled={einvEnabled} ewbSourceKind={ewbSourceKind} gstPortalFiles={gstPortalFiles} ewaybillPortalFiles={ewaybillPortalFiles} einvoiceFiles={einvFiles} disabled={Boolean(running)} onToggleEwb={setEwbEnabled} onToggleEinvoice={setEinvEnabled} onSourceKindChange={setEwbSourceKind} onBrowse={async (kind) => { const paths = await pickRecoSourceFiles(defaultDownloadDir, kind === "einv" ? ["xls", "xlsx"] : ["csv", "xls", "xlsx", "zip"], `Select ${kind === "einv" ? "E-Invoice" : "E-Way Bill"} files`); await addPaths(kind, paths); return paths.length > 0; }} onUpload={async (kind, files) => { for (const file of files) { const current = kind === "einv" ? einvFiles : activeEwbFiles; const payload = { baseDir: defaultDownloadDir, gstinFolder: gstinFolder || "", kind, file, existingHashes: current.map((item) => item.sha256) }; let response = await uploadOutwardSource(payload); if (response.needsMonth) { const period = await new Promise<string | null>((resolve) => setImportMonthRequest({ fileName: file.name, suggestedPeriod: response.suggestedPeriod || "", sampledDates: response.sampledDates || 0, mixedMonths: Boolean(response.mixedMonths), resolve })); if (!period) continue; response = await uploadOutwardSource({ ...payload, period }); } if (response.notice) setPageNote(response.notice); if (response.file) addFile(kind, response.file); } }} onSelectPath={(kind, path) => addPaths(kind, [path])} onRemove={(kind, id) => kind === "einv" ? setEinvFiles((items) => items.filter((item) => item.path !== id)) : ewbSourceKind === "gst_portal" ? setGstPortalFiles((items) => items.filter((item) => item.path !== id)) : setEwaybillPortalFiles((items) => items.filter((item) => item.path !== id))} onClear={(kind) => kind === "einv" ? setEinvFiles([]) : ewbSourceKind === "gst_portal" ? setGstPortalFiles([]) : setEwaybillPortalFiles([])} onCreateEwbTemplate={async () => { const created = await createEwbTemplate({ baseDir: defaultDownloadDir, gstinFolder: gstinFolder || "" }); setPageNote(`EWB template created: ${created.storedPath}`); await openOutputPath(created.storedPath, defaultDownloadDir); }} onError={setPageError} /></div>
          <RecoSettingsBasicSections sections={toleranceSections} draft={settings.draft} isBusy={Boolean(running)} onUpdateDraft={settings.updateDraft} onUpdateBinding={settings.updateBinding} onOpenAdvanced={() => { setSettingsModalMode("algo"); setAdvancedOpen(true); }} onOpenGeneral={() => { setSettingsModalMode("general"); setAdvancedOpen(true); }} />
          <RecoSettingsBasicSections sections={exportSections} draft={settings.draft} isBusy={Boolean(running)} onUpdateDraft={settings.updateDraft} onUpdateBinding={settings.updateBinding} onOpenAdvanced={() => { setSettingsModalMode("algo"); setAdvancedOpen(true); }} onOpenGeneral={() => { setSettingsModalMode("general"); setAdvancedOpen(true); }} />
        </SharedRecoWorkspace>
      ) : <div className="purchase-page__layout"><div className="purchase-inline-note">Loading outward reconciliation setup...</div></div>}

      {advancedOpen && settings.setup && settings.draft ? <SharedRecoSettingsAdvancedModal draft={settings.draft} sections={settings.setup.uiSchema.advancedSections} generalSections={settings.setup.uiSchema.basicSections} mode={settingsModalMode} isBusy={Boolean(running)} onClose={() => setAdvancedOpen(false)} onUpdateDraft={settings.updateDraft} onOpenScoreWeights={() => setScoreWeightsOpen(true)} onSaveAndClose={async () => { await settings.persistSettings(settings.readEffectiveSettings(), true); setAdvancedOpen(false); }} onSaveAndRun={async () => run()} onRun={async () => run()} /> : null}
      {scoreWeightsOpen && settings.setup ? <PurchaseRecoScoreWeightsModal scoreWeights={settings.setup.scoreWeights} onClose={() => setScoreWeightsOpen(false)} /> : null}
      {tallyOpen ? <PurchaseRecoTallyModal onFileError={(message) => { if (message) postStatus("GENERAL_ERROR", message); }} tallyState={tallyState} isBusy={Boolean(running)} onClose={() => setTallyOpen(false)} onBrowseTallyFile={inputActions.handleBrowseTallyFile} onSelectExistingTallyPath={inputActions.handleSelectExistingTallyPath} onUploadTallyFile={inputActions.handleUploadTallyFile} onSetTallySheet={inputActions.handleSetTallySheet} onClearTallyFile={inputActions.handleClearTallyFile} onSetIgnoreReverseCharge={inputActions.handleSetIgnoreReverseCharge} onImportTally={async () => { await inputActions.handleImportTally(); setTallyOpen(false); }} /> : null}
      {prologue ? <PurchaseRecoPrologueModal config={salesConfig} reviewState={prologue} isBusy={Boolean(running)} onClose={() => void cancelReview().catch((error: Error) => setPageError(error.message))} onContinue={continueReview} downloadMissingDisabledReason={(prologue.missing_period_plan?.periods ?? []).some((period) => normalizedMonthFromCompact(period) > currentMaxMonth) ? "Future periods cannot be downloaded from the GST portal yet. Import the available return files from a folder." : ""} onDownloadMissing={async () => {
        const plan = prologue.missing_period_plan;
        const futurePeriods = (plan?.periods ?? []).filter((period) => normalizedMonthFromCompact(period) > currentMaxMonth);
        if (futurePeriods.length) {
          throw new Error(`${futurePeriods.map(normalizedMonthFromCompact).join(", ")} cannot be downloaded from the portal yet. Import the available files instead.`);
        }
        const portal = await ensurePortalReady();
        if (portal.state !== "logged_in" || !portal.sessionId) {
          throw new Error(portal.message || "GST portal login is required before downloading missing returns.");
        }
        const jobId = await startMissingPortalDownload({ sessionId: portal.sessionId, periods: plan?.periods ?? [], returnType: "GSTR1" });
        for (;;) {
          const status = await getDownloadJob(jobId);
          if (status.status === "running" || status.status === "background") {
            await new Promise((resolve) => window.setTimeout(resolve, 800));
            continue;
          }
          if (status.status !== "done" && !status.index_error) {
            throw new Error(status.errors?.[0] || status.message || "Missing GSTR 1 download failed.");
          }
          if (status.errors.length > (status.index_error ? 1 : 0)) {
            throw new Error(status.errors[0]);
          }
          if (status.files_downloaded < 1) {
            throw new Error("The GST portal download finished without producing any files. Please retry the missing-period download.");
          }
          break;
        }
        await continueReview();
      }} onImportMissingFolder={async () => returnImport.start({ missing: { "GSTR1 ZIP": prologue.missing_period_plan?.periods ?? [] }, onComplete: async () => continueReview() })} /> : null}
      <ImportMonthDialog request={importMonthRequest} onClose={() => setImportMonthRequest(null)} />
      {returnImport.review ? <ReturnImportReviewModal review={returnImport.review} selectedIds={returnImport.selectedIds} conflictAction={returnImport.conflictAction} isBusy={returnImport.isBusy} message={returnImport.message} onSelectedIdsChange={returnImport.setSelectedIds} onConflictActionChange={returnImport.setConflictAction} onChooseAnotherFolder={() => void returnImport.chooseAndReview()} onImport={() => void returnImport.execute()} onClose={returnImport.close} /> : null}
      {running ? <PurchaseRecoRunningModal title={running.title} activityTimeline progress={running.progress} statusLine={running.statusLine} logLines={running.logLines} showTimers isStopping={isStopping} onStop={async () => { setIsStopping(true); try { await stopRecoJob(running.jobId); } catch (error) { setIsStopping(false); setPageError(String(error)); } }} /> : null}
      {success && !success.dismissed ? <PurchaseRecoSuccessModal config={{ ...salesConfig, successTitle: "Outward reconciliation complete", booksOnlySummaryLabel: "Base only", portalOnlySummaryLabel: "Portal only" }} {...success} onClose={() => setSuccess(current => current && { ...current, dismissed: true })} onOpenFile={() => success.result.data?.outputPath ? openOutputPath(success.result.data.outputPath, defaultDownloadDir) : Promise.resolve()} onOpenFolder={() => openOutputFolder(success.result.data?.outputPath ?? "", defaultDownloadDir)} /> : null}
    </section>
  );
}
