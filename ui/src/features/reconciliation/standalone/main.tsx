import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ModuleRegistryContext } from "../../../app/modules/ModuleRegistryProvider";
import { FileSelector, type FileSelectorItem } from "../../../shared/components/FileSelector";
import { BOOKS_RECO_UI_CONFIG } from "../booksRecoConfig";
import { normalizeSharedRecoSettingsResponse } from "../recoSettingsApi";
import type { PurchaseRecoPeriodRow, UploadedInputFile } from "../purchaseRecoRecords";
import { SharedRecoWorkspace, SharedRecoRunFooter } from "../components/reco-settings/SharedRecoWorkspace";
import { SharedRecoSettingsBasicPanel } from "../components/reco-settings/SharedRecoSettingsBasicPanel";
import { SharedRecoSettingsAdvancedModal } from "../components/reco-settings/SharedRecoSettingsAdvancedModal";
import { createRecoSettingsDraft, parseRecoSettingsDraft } from "../components/reco-settings/recoSettingsState";
import { PurchaseRecoInputSection } from "../components/purchase-reco/PurchaseRecoInputSection";
import { PurchaseColumnMappingModal } from "../components/purchase-reco/PurchaseColumnMappingModal";
import { PurchaseRecoScoreWeightsModal } from "../components/purchase-reco/PurchaseRecoScoreWeightsModal";
import { PurchaseRecoTallyModal } from "../components/purchase-reco/PurchaseRecoTallyModal";
import { PurchaseRecoTopbarRange } from "../components/purchase-reco/PurchaseRecoTopbarRange";
import { PurchaseRecoPrologueModal } from "../components/purchase-reco/PurchaseRecoPrologueModal";
import { PurchaseRecoRunningModal, PurchaseRecoSuccessModal } from "../components/purchase-reco/PurchaseRecoStatusModal";
import type { TallyState } from "../components/purchase-reco/purchaseRecoFlowTypes";
import type { ReviewDraft } from "../components/purchase-reco/useRecoPrologueController";
import { usePurchaseColumnMapping } from "../components/purchase-reco/usePurchaseColumnMapping";
import { inspectColumns, message, openSavedWorkbook, pick, request, save, stage } from "./native";
import { useStandalonePurchaseRun } from "./useStandalonePurchaseRun";
import "./styles";

const config = BOOKS_RECO_UI_CONFIG.purchase_vs_2b;
const now = new Date();
const periods: PurchaseRecoPeriodRow[] = Array.from({ length: 120 }, (_, offset) => {
  const month = new Date(now.getFullYear(), now.getMonth() - 1 - offset, 1);
  return {
    period: String(month.getMonth() + 1).padStart(2, "0") + month.getFullYear(),
    label: month.toLocaleDateString("en-IN", { month: "short", year: "numeric" }),
    status: "manual", selectable: true, selected: false,
  };
});
const initialTally: TallyState = {
  b2bFile: null, b2bSheet: "", cdnFile: null, cdnSheet: "",
  ignoreReverseCharge: true, summary: "", warning: "", rowCount: 0, importRef: "",
};
function tallyOptions(tally: TallyState) {
  return {
    b2b_sheet: tally.b2bSheet, cdn_sheet: tally.cdnSheet || undefined,
    notes: tally.cdnFile?.storedPath, ignore_reverse_charge: tally.ignoreReverseCharge,
  };
}

type Setup = ReturnType<typeof normalizeSharedRecoSettingsResponse>;
function PurchaseWorkspace() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [setupError, setSetupError] = useState("");
  const [setupAttempt, setSetupAttempt] = useState(0);
  const [draft, setDraft] = useState<ReturnType<typeof createRecoSettingsDraft>>({});
  const [purchase, setPurchase] = useState<UploadedInputFile | null>(null);
  const [returns, setReturns] = useState<FileSelectorItem[]>([]);
  const [selectedPeriods, setPeriods] = useState<Record<string, boolean>>({ [periods[0].period]: true });
  const [tallyDraft, setTallyDraft] = useState<TallyState>(initialTally);
  const [importedTally, setImportedTally] = useState<TallyState | null>(null);
  const [dialog, setDialog] = useState<"general" | "algo" | "tally" | null>(null);
  const [scoreWeightsOpen, setScoreWeightsOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [savedPath, setSavedPath] = useState<string | null>(null);
  const [fileBusy, setFileBusy] = useState(false);
  const workflow = useStandalonePurchaseRun();
  const { prologueState: review, runningState: running, result } = workflow;
  useEffect(() => { setSavedPath(null); }, [result]);
  const busy = fileBusy || Boolean(running);
  const mapping = usePurchaseColumnMapping(purchase?.storedPath, Boolean(purchase && !importedTally && /\.(xlsx|csv)$/i.test(purchase.fileName)), inspectColumns);

  useEffect(() => {
    let active = true;
    setSetupError("");
    void request<Parameters<typeof normalizeSharedRecoSettingsResponse>[0]>("setup").then((raw) => {
      if (!active) return;
      const next = normalizeSharedRecoSettingsResponse(raw);
      for (const section of [...next.uiSchema.basicSections, ...next.uiSchema.advancedSections]) {
        if (section.kind === "field_group") {
          section.fields = section.fields.filter((field) => field.id !== "purchase_sysgen_validation_source");
        }
      }
      setDraft(createRecoSettingsDraft(next.effectiveSettings, next.uiSchema));
      setSetup(next);
    }).catch((error: unknown) => { if (active) setSetupError(message(error)); });
    return () => { active = false; };
  }, [setupAttempt]);

  const setWorkbook = (file: UploadedInputFile | null) => {
    setPurchase(file);
    setImportedTally(null);
  };
  const appendReturns = (files: UploadedInputFile[]) => {
    const next = [...returns, ...files.map((file) => ({ id: file.storedPath, label: file.fileName }))];
    setReturns(next);
    return next;
  };
  const closeDialog = () => setDialog(null);
  const updateDraft = (id: string, value: string | boolean) => setDraft((current) => ({ ...current, [id]: value }));
  const validateSettings = () => setup && parseRecoSettingsDraft(draft, setup.effectiveSettings, setup.uiSchema);
  const selected = periods.filter((row) => selectedPeriods[row.period]).map((row) => row.period);
  const canRun = Boolean(setup && purchase && returns.length && selected.length && mapping.canRun);

  const perform = async (action: () => Promise<unknown>) => {
    setNotice("");
    setFileBusy(true);
    try { await action(); } catch (error) { setNotice(message(error)); }
    finally { setFileBusy(false); }
  };

  const inputs = (files = returns) => ({
    purchase: purchase?.storedPath, returns: files.map((file) => file.id), periods: selected,
    tally: importedTally ? tallyOptions(importedTally) : undefined, mapping: mapping.applied,
    settings: Object.fromEntries(Object.entries(validateSettings() ?? {}).filter(([key, value]) => value !== setup?.effectiveSettings[key])),
  });
  const prepare = () => workflow.execute(() => workflow.prepare(inputs()));
  const addMissing = async (reviewDraft: ReviewDraft) => {
    setFileBusy(true);
    await workflow.execute(async () => {
      const files = await pick("returns");
      if (!files.length) return;
      const next = [...returns, ...files.map((file) => ({ id: file.storedPath, label: file.fileName }))];
      await workflow.prepare(inputs(next), reviewDraft, () => setReturns(next));
    }).finally(() => setFileBusy(false));
  };
  const updateTallyFile = async (kind: "b2b" | "cdn", file: UploadedInputFile) => {
    const sheetNames = await request<string[]>("sheets", { source: file.storedPath });
    setTallyDraft((current) => ({ ...current, [kind + "File"]: { ...file, sheetNames }, [kind + "Sheet"]: sheetNames[0] ?? "" }));
  };

  return <main className="purchase-page local-workspace">
    <header className="workspace-page-header">
      <div className="workspace-page-header__titles">
        <h1 className="workspace-page-header__label">Purchase vs GSTR-2B</h1>
      </div>
      <div className="workspace-topbar__period-slot">
        <PurchaseRecoTopbarRange periodRows={periods} selectedPeriods={selectedPeriods}
          onSelectionChange={setPeriods} onErrorChange={setNotice} />
      </div>
    </header>
    <SharedRecoWorkspace ariaLabel="Purchase vs GSTR-2B" footerAfterCard={4}
      banners={<>
        {notice ? <div className="purchase-inline-note" role="status">{notice}</div> : null}
        {!review && workflow.error ? <div className="purchase-inline-error" role="alert">{workflow.error}</div> : null}
      </>}
      footer={<SharedRecoRunFooter isBusy={busy} canRun={canRun} onRun={() => void prepare()} />}
    >
      <div className="preco-basic__column">
        <section className="preco-basic__section ui-section-card">
          <div className="preco-basic__section-header ui-section-header"><h3>GSTR 2B</h3></div>
          <div className="source-data-tabs local-source-tab"><span>Import</span></div>
          <div className="source-data-body">
            <div className="source-data-import">
              <FileSelector ariaLabel="GSTR 2B return files" accept=".json" allowedExtensions={[".json"]}
                files={returns} placeholder="Paste/drop JSON files here to import" multiple maxVisibleRows={4}
                disabled={busy} onBrowse={async () => { await perform(async () => appendReturns(await pick("returns"))); return true; }}
                actionButton={{ label: "Clear", disabled: !returns.length || busy, onClick: () => setReturns([]) }}
                onUploadFiles={(files) => perform(async () => {
                  const staged: UploadedInputFile[] = [];
                  for (const file of files) staged.push(await stage("returns", file));
                  appendReturns(staged);
                })}
                onRemoveFile={(id) => setReturns((current) => current.filter((file) => file.id !== id))} onError={setNotice} />
            </div>
          </div>
        </section>
      </div>
      <div className="preco-basic__column">
        <PurchaseRecoInputSection config={config} purchaseFile={purchase} isBusy={busy}
          statusText={purchase ? (importedTally?.summary ?? "Selected") : config.inputStatusPlaceholder}
          onBrowsePurchaseFile={async () => {
            await perform(async () => { const [file] = await pick("purchase"); if (file) setWorkbook(file); });
            return true;
          }}
          onUploadPurchaseFile={(file) => perform(async () => setWorkbook(await stage("purchase", file)))}
          onCreateTemplate={() => perform(async () => { await request("template"); await save(true); })}
          onClearPurchaseFile={() => setWorkbook(null)} onOpenTally={() => {
            setTallyDraft(importedTally ?? initialTally);
            setDialog("tally");
          }}
          onError={setNotice} tallyButtonLabel={config.tallyButtonLabel}
          columnMapping={{ enabled: mapping.enabled, openModal: mapping.openModal }} />
      </div>
      {setup ? <SharedRecoSettingsBasicPanel sections={setup.uiSchema.basicSections} draft={draft} isBusy={busy}
        onUpdateDraft={updateDraft}
        onUpdateBinding={(ids, value) => setDraft((current) => ({ ...current, ...Object.fromEntries(ids.map((id) => [id, value])) }))}
        onOpenAdvanced={() => setDialog("algo")} onOpenGeneral={() => setDialog("general")} /> :
        <div className="purchase-inline-note" role={setupError ? "alert" : "status"}>
          {setupError || "Loading reconciliation settings…"}
          {setupError ? <button type="button" className="purchase-button purchase-button--ghost" onClick={() => setSetupAttempt((value) => value + 1)}>Retry</button> : null}
        </div>}
    </SharedRecoWorkspace>
    {setup && (dialog === "general" || dialog === "algo") && <SharedRecoSettingsAdvancedModal
      draft={draft} sections={setup.uiSchema.advancedSections} generalSections={setup.uiSchema.basicSections}
      mode={dialog} isBusy={busy} onClose={closeDialog} onUpdateDraft={updateDraft}
      onOpenScoreWeights={() => setScoreWeightsOpen(true)}
      onSaveAndClose={async () => { validateSettings(); closeDialog(); }}
      onSaveAndRun={async () => { validateSettings(); closeDialog(); if (canRun) await prepare(); }}
      onRun={async () => { validateSettings(); closeDialog(); if (canRun) await prepare(); }} />}
    {setup && scoreWeightsOpen && <PurchaseRecoScoreWeightsModal scoreWeights={setup.scoreWeights} onClose={() => setScoreWeightsOpen(false)} />}
    {dialog === "tally" && <PurchaseRecoTallyModal tallyState={tallyDraft} isBusy={busy} onClose={closeDialog}
      onBrowseTallyFile={async (kind) => {
        const [file] = await pick("tally");
        if (file) await updateTallyFile(kind, file);
        return true;
      }}
      onUploadTallyFile={async (kind, file) => updateTallyFile(kind, await stage("tally", file))}
      onSetTallySheet={(kind, sheet) => setTallyDraft((current) => ({ ...current, [kind + "Sheet"]: sheet }))}
      onClearTallyFile={(kind) => setTallyDraft((current) => ({ ...current, [kind + "File"]: null, [kind + "Sheet"]: "" }))}
      onSetIgnoreReverseCharge={(ignoreReverseCharge) => setTallyDraft((current) => ({ ...current, ignoreReverseCharge }))}
      onImportTally={async () => {
        if (!tallyDraft.b2bFile) throw new Error("Select the B2B Purchases file first.");
        const source = tallyDraft.b2bFile.storedPath;
        const imported = await request<{ rowCount: number; summary: string }>("tally", { source, ...tallyOptions(tallyDraft) });
        if (!imported.rowCount) throw new Error("The selected Tally sheets did not contain purchase rows.");
        setWorkbook(tallyDraft.b2bFile);
        setImportedTally({ ...tallyDraft, ...imported, importRef: source });
        closeDialog();
      }} />}
    {mapping.open && <PurchaseColumnMappingModal inspection={mapping.inspection} loading={mapping.loading}
      error={mapping.error} onClose={mapping.closeModal} onClearError={mapping.clearError}
      onPreview={mapping.preview} onRefreshHeaderRow={mapping.refreshHeaderRow}
      onRefreshSheet={mapping.refreshSheet} onApply={mapping.apply} />}
    {review && <PurchaseRecoPrologueModal key={review.review_session_id} config={config}
      reviewState={review} isBusy={busy} suspended={Boolean(running)} error={workflow.error} restoredPhases={workflow.restoredPhases}
      onClose={() => { if (!busy) { workflow.setError(""); workflow.setPrologueState(null); } }}
      onContinue={async (approved) => { await workflow.execute(() => workflow.run(inputs(), review, approved)); }}
      onImportMissingFolder={addMissing} onImportTraceFiles={addMissing}
      importMissingLabel="Add GSTR-2B JSONs" enableMinimalMissingRecovery />}
    {running && <PurchaseRecoRunningModal {...running} activityTimeline showTimers isStopping={workflow.isStoppingReco}
      onStop={workflow.stopRunning} />}
    {result && <PurchaseRecoSuccessModal config={config} result={result} onClose={() => workflow.setResult(null)}
      savedPath={savedPath} onSaveWorkbook={savedPath ? undefined : async () => { const path = await save(false); if (path) setSavedPath(path); }}
      onOpenFile={savedPath ? () => openSavedWorkbook(false) : undefined}
      onOpenFolder={savedPath ? () => openSavedWorkbook(true) : undefined} />}
  </main>;
}

const root = createRoot(document.getElementById("root")!);
root.render(<ModuleRegistryContext.Provider value={{ records: new Map(), hasModule: () => false, loaded: true }}>
  <PurchaseWorkspace />
</ModuleRegistryContext.Provider>);
