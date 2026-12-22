import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { WorkspacePageHeader } from "../../../app/shell/WorkspacePageHeader";
import { captureApplicationSession, checkedApplicationResult } from "../../../api/appSession";
import { requestFormData } from "../../../api/client";
import type { SelectedClient, PortalStatus } from "../../clients/records";
import { useReturnImportFlow } from "../../returnImport/useReturnImportFlow";
import { ReturnImportReviewModal } from "../../returnImport/ReturnImportReviewModal";
import { answerPackage, fetchClientPackage, fetchPackageCatalog, openPackageFolder, retryPackage, startPackage, stopPackage, type PackageSelection } from "../annualPackageApi";
import { PackageSelections } from "./PackageSelections";
import { PackagePrompt } from "./PackagePrompt";
import { SharedRecoWorkspace } from "../../reconciliation/components/reco-settings/SharedRecoWorkspace";
import { PurchaseRecoRunningModal, WorkflowResultModal } from "../../reconciliation/components/purchase-reco/PurchaseRecoStatusModal";
import "../../../styles/purchase-reco-page.css";
import "../../../styles/purchase-reco-basic.css";
import "../../../styles/purchase-reco-buttons.css";
import "../../../styles/annual-package.css";

export function AnnualPackagePage({ selectedClient, defaultDownloadDir, onNavigateBack, ensurePortalReady }: { selectedClient: SelectedClient; defaultDownloadDir: string; onNavigateBack: () => void; ensurePortalReady: () => Promise<PortalStatus> }) {
  const generation = captureApplicationSession();
  const queryClient = useQueryClient();
  const queryKey = ["annual-package", generation, selectedClient.clientId];
  const catalog = useQuery({ queryKey: ["annual-package-catalog", generation], queryFn: ({ signal }) => fetchPackageCatalog(signal) });
  const current = useQuery({ queryKey, queryFn: ({ signal }) => fetchClientPackage(selectedClient.clientId, signal), refetchInterval: query => ["running", "awaiting_input", "stopping"].includes(query.state.data?.job?.status ?? "") ? 1200 : false });
  const [selected, setSelected] = useState<string[]>([]);
  const [settings, setSettings] = useState<Record<string, { validate: boolean; loading: boolean }>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [stopPending, setStopPending] = useState(false);
  const [dismissedResult, setDismissedResult] = useState<string | null>(null);
  const attempt = useRef<{ payload: string; id: string } | null>(null);
  const mounted = useRef(true);
  const actionInFlight = useRef(false);
  const selectionInitialized = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    if (!catalog.data || selectionInitialized.current) return;
    selectionInitialized.current = true;
    setSelected(catalog.data.outputs.map(item => item.key));
  }, [catalog.data]);
  const job = current.data?.job;
  const running = ["running", "awaiting_input", "stopping"].includes(job?.status ?? "");
  const starting = busy && !job;
  const packageLogLines = useMemo(() => job ? (job.messages?.length ? job.messages : [job.message, ...job.rows.filter(row => row.status !== "waiting").map(row => `${row.label}: ${row.status}`)]) : [], [job]);
  const frozen = busy || running;
  const consos = selected.filter(key => key.startsWith("conso:")).map(key => key.split(":")[1]);
  const settingsBusy = consos.some(kind => !settings[kind] || settings[kind].loading);
  const importFlow = useReturnImportFlow(selectedClient, defaultDownloadDir);
  const changeSettings = useCallback((kind: string, validate?: boolean, loading?: boolean) => setSettings(previous => ({ ...previous, [kind]: { validate: validate ?? previous[kind]?.validate ?? true, loading: loading ?? previous[kind]?.loading ?? true } })), []);
  const execute = async (operation: () => Promise<unknown>) => {
    if (actionInFlight.current) return;
    actionInFlight.current = true;
    setBusy(true); setError("");
    try { checkedApplicationResult(await operation(), generation); if (mounted.current) await queryClient.invalidateQueries({ queryKey }); }
    catch (cause) { if (mounted.current && captureApplicationSession() === generation) setError(cause instanceof Error ? cause.message : "The annual package could not continue."); }
    finally { actionInFlight.current = false; if (mounted.current && captureApplicationSession() === generation) setBusy(false); }
  };
  const buildSelection = (selection: PackageSelection) => execute(async () => {
    const payload = JSON.stringify(selection);
    if (attempt.current?.payload !== payload) attempt.current = { payload, id: crypto.randomUUID() };
    checkedApplicationResult(null, generation);
    if (!mounted.current) return;
    const started = await startPackage(selection, attempt.current.id);
    queryClient.setQueryData(queryKey, { job: started });
    // Keep IDs for failed-start retries; a later click must start a fresh run.
    attempt.current = null;
  });
  const build = () => buildSelection({ client_id: selectedClient.clientId, outputs: selected, conso_validation: Object.fromEntries(consos.map(kind => [kind, settings[kind].validate])) });
  const downloadGstr9 = () => buildSelection({ client_id: selectedClient.clientId, outputs: catalog.data?.outputs.filter(item => item.family === "GSTR-9 Package").map(item => item.key) ?? [], conso_validation: {} });
  const downloadComparison = () => buildSelection({ client_id: selectedClient.clientId, outputs: ["comparison:tax_itc"], conso_validation: {} });
  const exportWorkings = () => buildSelection({ client_id: selectedClient.clientId, outputs: ["portal:summary_pdf", "portal:draft_pdf", "workings:gstr9"], conso_validation: {} });
  const changeSelection = (next: string[]) => {
    const pdfs = ["portal:summary_pdf", "portal:draft_pdf"];
    const working = "workings:gstr9";
    if (next.includes(working) && !selected.includes(working)) next = [...new Set([...next, ...pdfs])];
    else if (next.includes(working) && pdfs.some(key => selected.includes(key) && !next.includes(key))) next = next.filter(key => key !== working);
    setSelected(next);
  };
  const answer = (action: string, selectedParts: string[] = []) => execute(async () => {
    if (!job?.prompt) return;
    let sid = "";
    if (action.startsWith("download_") || action === "retry_login") {
      const portal = await ensurePortalReady();
      checkedApplicationResult(null, generation);
      if (portal.state !== "logged_in" || !portal.sessionId) throw new Error(portal.message || "Complete GST login before continuing.");
      sid = portal.sessionId;
    }
    await answerPackage(job.job_id, job.prompt.id, action, sid, selectedParts);
  });
  const stop = async () => {
    if (!job || stopPending) return;
    setStopPending(true); setError("");
    try {
      const stopped = await stopPackage(job.job_id);
      checkedApplicationResult(stopped, generation);
      if (mounted.current) queryClient.setQueryData(queryKey, { job: stopped });
    } catch (cause) {
      if (mounted.current && captureApplicationSession() === generation) setError(cause instanceof Error ? cause.message : "Could not request stop. Please try again.");
    } finally { if (mounted.current) setStopPending(false); }
  };
  const importMissing = () => {
    if (!job?.prompt?.missing_payload) return;
    const reco = job.prompt.kind === "reco_missing_2b";
    const missing = job.prompt.missing_payload;
    void importFlow.start({ missing, onComplete: async () => { await answer(reco ? "recheck_2b" : "proceed"); } }).catch(cause => setError(String(cause)));
  };
  const uploadTable8a = async (files: File[]) => {
    for (const file of files) {
      const body = new FormData();
      body.append("file", file);
      body.append("gstin_folder", selectedClient.gstinFolder ?? "");
      body.append("fy", catalog.data?.fy ?? "");
      checkedApplicationResult(await requestFormData("/api/reco/books/8a/upload", body), generation);
    }
    await answer("check_8a");
  };
  return <section className="purchase-page preparation-page">
    <WorkspacePageHeader sectionLabel="ANNUAL PACKAGE" subLabel="FY 2025-26" onNavigateBack={onNavigateBack} />
    {catalog.isPending ? <p>Loading annual package selections…</p> : catalog.isError ? <p role="alert">Could not load annual package selections.</p> : <SharedRecoWorkspace ariaLabel="Annual Package outputs" downloadIndexClient={selectedClient} footerAfterCard={3} footer={<footer className="package-footer"><span>{selected.length} outputs selected</span><button type="button" className="purchase-button purchase-button--primary" disabled={frozen || settingsBusy || !selected.length || current.isPending || current.isError} onClick={() => void build()}>{busy ? "Working…" : running ? "Annual package running…" : "Build Annual Package"}</button></footer>}><PackageSelections outputs={catalog.data.outputs} selected={selected} disabled={frozen || current.isPending || current.isError} onChange={changeSelection} onSettingsChange={changeSettings} onDownloadGstr9={() => void downloadGstr9()} onDownloadComparison={() => void downloadComparison()} onExportWorkings={() => void exportWorkings()} /></SharedRecoWorkspace>}
    {error || current.isError ? <p role="alert">{error || "Could not retrieve annual package progress. Refresh before starting another run."}</p> : null}
    {(starting || running) && (!job?.prompt || busy) && !importFlow.review ? <PurchaseRecoRunningModal title="Preparing annual package" activityTimeline progress={job?.progress} statusLine={error || job?.message || "Starting package…"} logLines={packageLogLines} showTimers isStopping={stopPending || job?.status === "stopping"} onStop={job ? stop : undefined} /> : null}
    {job && !running && dismissedResult !== job.job_id ? <WorkflowResultModal title={job.status === "complete" ? "Annual package complete" : job.status === "completed_with_issues" ? "Annual package completed with issues" : job.status === "cancelled" ? "Annual package stopped" : "Annual package incomplete"} onClose={() => setDismissedResult(job.job_id)} actions={<>
        <button type="button" className="purchase-button purchase-button--ghost" disabled={busy} onClick={() => setDismissedResult(job.job_id)}>Close</button>
        {job.has_files && <button type="button" className="purchase-button purchase-button--primary" disabled={busy} onClick={() => void execute(() => openPackageFolder(job.job_id))}>Open Folder</button>}
        <button type="button" className="purchase-button purchase-button--ghost" disabled={busy} onClick={() => { setDismissedResult(null); void execute(() => retryPackage(job.job_id)); }}>Retry unfinished outputs</button>
      </>}><div className="package-progress package-progress--modal">
      {job.status !== "complete" ? <p role="status">{job.message}</p> : null}
      <ul className="package-results">
        {job.rows.map(row => <li key={row.key} className="package-result">
          <h3>{row.label} <span className="package-result__status">{row.status.replace(/_/g, " ")}</span></h3>
          {row.message ? <p>{row.message}</p> : null}
          {row.notes.length ? <ul>{row.notes.map((note, index) => <li key={`${index}-${note}`}>{note}</li>)}</ul> : null}
          {row.files.length ? <ul aria-label={`${row.label} files`}>{row.files.map(file => <li key={file}>{file}</li>)}</ul> : null}
        </li>)}
      </ul>
    </div></WorkflowResultModal> : null}
    {job?.prompt && !busy && !importFlow.review ? <PackagePrompt jobId={job.job_id} prompt={job.prompt} busy={busy} onAction={(action, selectedParts) => void answer(action, selectedParts)} onImport={importMissing} onUploadTable8a={uploadTable8a} /> : null}
    {importFlow.review ? <ReturnImportReviewModal review={importFlow.review} selectedIds={importFlow.selectedIds} conflictAction={importFlow.conflictAction} isBusy={importFlow.isBusy} message={importFlow.message} onSelectedIdsChange={importFlow.setSelectedIds} onConflictActionChange={importFlow.setConflictAction} onChooseAnotherFolder={() => void importFlow.chooseAndReview().catch(cause => setError(String(cause)))} onImport={() => void importFlow.execute().catch(cause => setError(String(cause)))} onClose={importFlow.close} /> : null}
  </section>;
}
