import { useMemo, useRef, useState } from "react";
import { WorkspacePageHeader } from "../../../app/shell/WorkspacePageHeader";
import type { SelectedClient } from "../../clients/records";
import { BOOKS_RECO_UI_CONFIG } from "../booksRecoConfig";
import { getRandomRecoJob, startRandomRecoJob, selectExistingRandomRecoInput, uploadRandomRecoInput } from "../randomRecoApi";
import { ApiError } from "../../../api/client";
import { restoreCompatibleReviewDecisions } from "../restoreReviewDecisions";
import type { PurchaseReviewState } from "../purchaseRecoRecords";
import { continueRecoReview, stopRecoJob } from "../api";
import { useRemoteRecoRecovery, useWaitingRecoRun } from "../../../api/useRemoteRecoRecovery";
import { isRemoteBrowser } from "../../../api/runtimeMode";
import "../../../styles/purchase-reco-page.css";
import "../../../styles/purchase-reco-buttons.css";
import "../../../styles/purchase-reco-basic.css";
import "../../../styles/purchase-reco-input.css";
import "../../../styles/purchase-modal-shell.css";
import "../../../styles/purchase-advanced-modal.css";
import "../../../styles/purchase-score-tier-tables.css";
import "../../../styles/purchase-settings-fields.css";
import "../../../styles/purchase-preview-tables.css";
import "../../../styles/purchase-reco-prologue.css";
import "../../../styles/purchase-modal-responsive.css";
import "../../../styles/purchase-reco-status.css";
import { openOutputFolder, openOutputPath } from "../../../shared/openOutputPath";
import { PurchaseRecoScoreWeightsModal } from "./purchase-reco/PurchaseRecoScoreWeightsModal";
import { RandomDuplicateReviewModal } from "./random-reco/RandomDuplicateReviewModal";
import { PurchaseRecoRunningModal, PurchaseRecoSuccessModal, RecoResultNote } from "./purchase-reco/PurchaseRecoStatusModal";
import { RandomRecoSourceSection } from "./random-reco/RandomRecoSourceSection";
import { browseRandomRecoSource, createRandomRecoTemplateFile } from "./random-reco/randomRecoHelpers";
import { SharedRecoSettingsAdvancedModal } from "./reco-settings/SharedRecoSettingsAdvancedModal";
import { SharedRecoSettingsBasicPanel } from "./reco-settings/SharedRecoSettingsBasicPanel";
import { SharedRecoRunFooter, SharedRecoWorkspace } from "./reco-settings/SharedRecoWorkspace";
import { useSharedRecoSettings } from "./reco-settings/useSharedRecoSettings";
import type { UploadedInputFile } from "../purchaseRecoRecords";
import { makeRecoCompletion, type RecoCompletion } from "../recoCompletion";
type RandomRecoPageProps = {
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  onNavigateBack: () => void;
  postStatus: (
    category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR",
    message: string,
  ) => void;
};

type SourceState = {
  file: UploadedInputFile | null;
  label: string;
};

type SourceKey = "anchor" | "satellite1";

const config = BOOKS_RECO_UI_CONFIG.random_reco;
const DATASET_LABEL_MAX_LENGTH = 12;
const DEFAULT_ANCHOR_LABEL = "Dataset 1";
const DEFAULT_SATELLITE_1_LABEL = "Dataset 2";

function cleanDatasetLabel(value: string, fallback: string) {
  const cleaned = value.trim().slice(0, DATASET_LABEL_MAX_LENGTH);
  return cleaned || fallback;
}

export function RandomRecoPage({ selectedClient, defaultDownloadDir, onNavigateBack, postStatus }: RandomRecoPageProps) {
  const [advancedModalOpen, setAdvancedModalOpen] = useState(false); const [settingsModalMode, setSettingsModalMode] = useState<"general" | "algo">("algo");
  const [scoreWeightsOpen, setScoreWeightsOpen] = useState(false);
  const [anchor, setAnchor] = useState<SourceState>({ file: null, label: DEFAULT_ANCHOR_LABEL });
  const [satellite1, setSatellite1] = useState<SourceState>({ file: null, label: DEFAULT_SATELLITE_1_LABEL });
  const [pageNote, setPageNote] = useState("");
  const [runningState, setRunningState] = useState<{ title: string; statusLine: string; logLines?: string[]; progress?: import("../../../shared/workflowProgress").WorkflowProgress | null } | null>(null);
  const [reviewJobId, setReviewJobId] = useState<string | null>(null);
  const [successResult, setSuccessResult] = useState<RecoCompletion | null>(null);
  const [duplicateReview, setDuplicateReview] = useState<any>(null);
  const activeJobIdRef = useRef<string | null>(null);
  const stopRequestedRef = useRef(false);
  const settings = useSharedRecoSettings({
    recoKind: "random_reco",
    defaultDownloadDir,
    gstinFolder: selectedClient.gstinFolder,
  });

  const canRun = useMemo(
    () => Boolean(settings.setup && settings.draft && anchor.file?.storedPath && satellite1.file?.storedPath && anchor.label.trim() && satellite1.label.trim() && anchor.label.trim() !== satellite1.label.trim()),
    [anchor.file?.storedPath, anchor.label, satellite1.file?.storedPath, satellite1.label, settings.draft, settings.setup],
  );
  const datasetOptionLabelOverrides = useMemo(() => {
    const anchorLabel = cleanDatasetLabel(anchor.label, DEFAULT_ANCHOR_LABEL);
    const satelliteLabel = cleanDatasetLabel(satellite1.label, DEFAULT_SATELLITE_1_LABEL);
    return {
      export_party_name_source: {
        books: `${anchorLabel}, if not ${satelliteLabel}`,
        portal: `${satelliteLabel}, if not ${anchorLabel}`,
        both: "Keep both",
      },
    };
  }, [anchor.label, satellite1.label]);

  function setSourceLabel(key: SourceKey, value: string) {
    const nextValue = value.slice(0, DATASET_LABEL_MAX_LENGTH);
    if (key === "anchor") {
      setAnchor((current) => ({ ...current, label: nextValue }));
      return;
    }
    setSatellite1((current) => ({ ...current, label: nextValue }));
  }

  function setSourceFile(key: SourceKey, file: UploadedInputFile | null) {
    if (key === "anchor") {
      setAnchor((current) => ({ ...current, file }));
      return;
    }
    setSatellite1((current) => ({ ...current, file }));
  }

  async function browseSource(key: SourceKey, title: string) {
    if (!selectedClient.gstinFolder) {
      throw new Error("Client folder not found for selected client.");
    }
    const selected = await browseRandomRecoSource({ defaultDownloadDir, gstinFolder: selectedClient.gstinFolder, title });
    if (!selected) {
      return false;
    }
    setSourceFile(key, selected);
    return true;
  }

  async function createTemplate(key: SourceKey, templateName: string) {
    if (!selectedClient.gstinFolder) {
      throw new Error("Client folder not found for selected client.");
    }
    const created = await createRandomRecoTemplateFile({ defaultDownloadDir, gstinFolder: selectedClient.gstinFolder, templateName });
    setSourceFile(key, created);
    setPageNote("");
    postStatus("DOWNLOAD_PROGRESS", config.workbookTemplateStoredMessage.replace("{path}", created.storedPath));
    await openOutputPath(created.storedPath, defaultDownloadDir).catch(() => undefined);
  }

  async function runReco(effectiveSettings = settings.readEffectiveSettings(), reviewState: Record<string, unknown> = {}) {
    if (!selectedClient.gstinFolder) {
      throw new Error("Client folder not found for selected client.");
    }
    const anchorPath = anchor.file?.storedPath ?? "";
    const satellitePath = satellite1.file?.storedPath ?? "";
    if (!anchorPath || !satellitePath) {
      throw new Error("Select both dataset files.");
    }
    const anchorLabel = cleanDatasetLabel(anchor.label, DEFAULT_ANCHOR_LABEL);
    const satelliteLabel = cleanDatasetLabel(satellite1.label, DEFAULT_SATELLITE_1_LABEL);
    if (anchorLabel === satelliteLabel) {
      throw new Error("Dataset names must be different.");
    }
    setSuccessResult(null);
    setRunningState({ title: "Starting workspace", statusLine: "Preparing random reco..." });
    const startPayload = {
      baseDir: defaultDownloadDir,
      gstinFolder: selectedClient.gstinFolder,
      anchorPath,
      satellite1Path: satellitePath,
      anchorLabel,
      satellite1Label: satelliteLabel,
      algoConfig: effectiveSettings,
      reviewState,
    };
    let job;
    let expiredReview: PurchaseReviewState | null = null;
    try {
      job = await startRandomRecoJob(startPayload);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        throw new Error("Source changed; reprepare required. Your previous decisions were not applied.");
      }
      if (!(error instanceof ApiError) || error.status !== 410 || !Object.keys(reviewState).length) throw error;
      expiredReview = reviewState as PurchaseReviewState;
      setRunningState({ title: "Starting workspace", statusLine: "Review expired. Preparing it again..." });
      job = await startRandomRecoJob({ ...startPayload, reviewState: {} });
    }
    await trackJob(job.jobId, expiredReview);
  }
  async function trackJob(jobId: string, expiredReview: PurchaseReviewState | null = null) {
    activeJobIdRef.current = jobId;
    stopRequestedRef.current = false;
    for (;;) {
      const status = await getRandomRecoJob(jobId);
      if (!stopRequestedRef.current) {
        setRunningState({ title: "Running reconciliation", statusLine: status.lastMessage || status.message || "Running random reco...", logLines: status.messages, progress: status.progress });
      }
      if (status.status === "running" || status.status === "stopping") {
        await new Promise((resolve) => window.setTimeout(resolve, 900));
        continue;
      }
      activeJobIdRef.current = null;
      if (status.status === "stopped") {
        setRunningState(null);
        stopRequestedRef.current = false;
        setPageNote("Reco Cancelled.");
        postStatus("CONSO_PROGRESS", "Reco Cancelled.");
        return;
      }
      if (status.status === "awaiting_input") {
        if (!isRemoteBrowser()) setReviewJobId(jobId);
        setRunningState(null);
        const prepared = (status.data?.data?.reviewState ?? {}) as PurchaseReviewState;
        if (expiredReview) {
          const restored = restoreCompatibleReviewDecisions(expiredReview, prepared);
          setDuplicateReview(restored.reviewState);
          setPageNote(restored.resetPhases.length
            ? `Review expired. Decisions were reset for changed phases: ${restored.resetPhases.join(", ")}.`
            : "Review expired and compatible decisions were retained.");
        } else {
          setDuplicateReview(prepared);
        }
        return;
      }
      stopRequestedRef.current = false;
      if (status.status === "done" && status.data?.status === "success") {
        setRunningState({ title: "Running reconciliation", statusLine: status.lastMessage.startsWith("Completed") ? status.lastMessage : "Completed", logLines: status.messages, progress: status.progress });
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
        setRunningState(null);
        const outputPath = status.data.data?.outputPath;
        if (outputPath) void openOutputPath(outputPath, defaultDownloadDir, { selectFile: true }).catch(() => undefined);
        setSuccessResult(makeRecoCompletion(status, status.data));
        setPageNote(config.readyNote);
        return;
      }
      setRunningState(null);
      throw new Error(status.errors[0] || status.data?.message || config.runErrorText);
    }
  }

  useRemoteRecoRecovery(selectedClient.clientId, "random_reco", trackJob, settings.setPageError);
  useWaitingRecoRun(reviewJobId, () => { setReviewJobId(null); setDuplicateReview(null); });

  async function respondToReview(state?: PurchaseReviewState) {
    if (!reviewJobId) { setDuplicateReview(null); if (state) await runReco(settings.readEffectiveSettings(), state); return; }
    if (!state) { await stopRecoJob(reviewJobId); setReviewJobId(null); setDuplicateReview(null); return; }
    const jobId = await continueRecoReview(reviewJobId, state);
    setReviewJobId(null);
    setDuplicateReview(null);
    await trackJob(jobId);
  }

  async function handleStopReco() {
    const jobId = activeJobIdRef.current;
    if (!jobId || stopRequestedRef.current) {
      return;
    }
    stopRequestedRef.current = true;
    settings.setPageError("");
    setRunningState((current) => current && { ...current, statusLine: "Stopping reconciliation..." });
    try { await stopRecoJob(jobId); }
    catch (error) { stopRequestedRef.current = false; settings.setPageError(String(error)); }
  }

  const activeSources = [
    { key: "anchor" as const, state: anchor, note: "Select file", browseTitle: "Select Dataset 1 file", templateName: cleanDatasetLabel(anchor.label, DEFAULT_ANCHOR_LABEL) },
    { key: "satellite1" as const, state: satellite1, note: `vs ${cleanDatasetLabel(anchor.label, DEFAULT_ANCHOR_LABEL)}`, browseTitle: "Select Dataset 2 file", templateName: cleanDatasetLabel(satellite1.label, DEFAULT_SATELLITE_1_LABEL) },
  ];

  return (
    <section className="purchase-page">
      <WorkspacePageHeader sectionLabel="Reconciliation" onNavigateBack={onNavigateBack} />
      {settings.setup && settings.draft ? (
        <SharedRecoWorkspace
          downloadIndexClient={selectedClient}
          footerAfterCard={activeSources.length + settings.setup.uiSchema.basicSections.filter((section) => section.kind === "field_group").length}
          banners={
            <>
              {settings.pageError ? <div className="purchase-inline-error">{settings.pageError}</div> : null}
              {successResult?.dismissed ? <RecoResultNote message={pageNote || successResult.result.message} logLines={successResult.logLines} /> : pageNote ? <div className="purchase-inline-note">{pageNote}</div> : null}
              {!selectedClient.gstinFolder ? <div className="purchase-inline-error">This client does not have a detected GSTIN folder in Downloads yet.</div> : null}
              {settings.isLoading ? <div className="purchase-inline-note">Loading random reco setup...</div> : null}
            </>
          }
          footer={
            <SharedRecoRunFooter
              isBusy={Boolean(runningState)}
              canRun={canRun}
              onRun={() => {
                void Promise.resolve()
                  .then(() => runReco())
                  .catch((error) => settings.setPageError(error instanceof Error ? error.message : config.runErrorText));
              }}
            />
          }
        >
          {activeSources.map((source) => (
            <div key={source.key} className="preco-basic__column">
              <RandomRecoSourceSection
                labelValue={source.state.label}
                file={source.state.file}
                isBusy={Boolean(runningState)}
                disabled={false}
                note={source.note}
                onLabelChange={(value) => setSourceLabel(source.key, value)}
                onBrowse={() => browseSource(source.key, source.browseTitle)}
                onSelectExistingPath={async (path) => {
                  if (!selectedClient.gstinFolder) {
                    throw new Error("Client folder not found for selected client.");
                  }
                  const selected = await selectExistingRandomRecoInput({ baseDir: defaultDownloadDir, gstinFolder: selectedClient.gstinFolder, path });
                  setSourceFile(source.key, selected);
                }}
                onUploadFile={async (file) => {
                  if (!selectedClient.gstinFolder) {
                    throw new Error("Client folder not found for selected client.");
                  }
                  const uploaded = await uploadRandomRecoInput({ baseDir: defaultDownloadDir, gstinFolder: selectedClient.gstinFolder, file });
                  setSourceFile(source.key, uploaded);
                }}
                onCreateTemplate={() => createTemplate(source.key, source.templateName)}
                onClear={() => setSourceFile(source.key, null)}
                onError={(message) => { settings.setPageError(message); if (message) postStatus("GENERAL_ERROR", message); }}
              />
            </div>
          ))}
          {/*
            Reserved for the later 3-way pass.
            Kept out of the UI until the feature is ready.
          */}
          <SharedRecoSettingsBasicPanel
            sections={settings.setup.uiSchema.basicSections}
            draft={settings.draft}
            isBusy={Boolean(runningState)}
            onUpdateDraft={settings.updateDraft}
            onUpdateBinding={settings.updateBinding}
            onOpenAdvanced={() => { setSettingsModalMode("algo"); setAdvancedModalOpen(true); }} onOpenGeneral={() => { setSettingsModalMode("general"); setAdvancedModalOpen(true); }}
            optionLabelOverrides={datasetOptionLabelOverrides}
          />
        </SharedRecoWorkspace>
      ) : (
        <div className="purchase-page__layout">
          {settings.pageError ? <div className="purchase-inline-error">{settings.pageError}</div> : null}
          {successResult?.dismissed ? <RecoResultNote message={pageNote || successResult.result.message} logLines={successResult.logLines} /> : pageNote ? <div className="purchase-inline-note">{pageNote}</div> : null}
          {!selectedClient.gstinFolder ? <div className="purchase-inline-error">This client does not have a detected GSTIN folder in Downloads yet.</div> : null}
          {settings.isLoading ? <div className="purchase-inline-note">Loading random reco setup...</div> : null}
        </div>
      )}

      {advancedModalOpen && settings.draft && settings.setup ? (
        <SharedRecoSettingsAdvancedModal
          draft={settings.draft}
          sections={settings.setup.uiSchema.advancedSections} generalSections={settings.setup.uiSchema.basicSections} mode={settingsModalMode}
          isBusy={Boolean(runningState)}
          onClose={() => setAdvancedModalOpen(false)}
          onUpdateDraft={settings.updateDraft}
          onOpenScoreWeights={() => setScoreWeightsOpen(true)}
          onSaveAndClose={async () => {
            await settings.persistSettings(settings.readEffectiveSettings(), true);
            setAdvancedModalOpen(false);
          }}
          onSaveAndRun={async () => {
            const effectiveSettings = settings.readEffectiveSettings();
            await settings.persistSettings(effectiveSettings, true);
            await runReco(effectiveSettings);
            setAdvancedModalOpen(false);
          }}
          onRun={async () => {
            await runReco(settings.readEffectiveSettings());
            setAdvancedModalOpen(false);
          }}
          optionLabelOverrides={datasetOptionLabelOverrides}
        />
      ) : null}
      {duplicateReview ? <RandomDuplicateReviewModal reviewState={duplicateReview} anchorLabel={cleanDatasetLabel(anchor.label, DEFAULT_ANCHOR_LABEL)} satelliteLabel={cleanDatasetLabel(satellite1.label, DEFAULT_SATELLITE_1_LABEL)} onClose={() => void respondToReview().catch((error: Error) => settings.setPageError(error.message))} onComplete={(state) => void respondToReview(state).catch((error: Error) => settings.setPageError(error.message))} /> : null}

      {scoreWeightsOpen && settings.setup ? (
        <PurchaseRecoScoreWeightsModal scoreWeights={settings.setup.scoreWeights} onClose={() => setScoreWeightsOpen(false)} />
      ) : null}

      {runningState ? <PurchaseRecoRunningModal title={runningState.title} activityTimeline progress={runningState.progress} statusLine={runningState.statusLine} logLines={runningState.logLines} showTimers onStop={handleStopReco} /> : null}
      {successResult && !successResult.dismissed ? (
        <PurchaseRecoSuccessModal
          config={config}
          {...successResult}
          onClose={() => setSuccessResult(current => current && { ...current, dismissed: true })}
          onOpenFile={() => openOutputPath(successResult.result.data?.outputPath ?? "", defaultDownloadDir)}
          onOpenFolder={() => openOutputFolder(successResult.result.data?.outputPath ?? "", defaultDownloadDir)}
        />
      ) : null}
    </section>
  );
}
