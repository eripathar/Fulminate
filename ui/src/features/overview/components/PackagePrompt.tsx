import { WorkflowWaitingContext, WorkflowWaitingStatus } from "../../../shared/components/WorkflowWaitingStatus";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { useState } from "react";
import { FileSelector } from "../../../shared/components/FileSelector";
import { uploadGstr9Pdf } from "../annualPackageApi";
import { ConsoAmendmentTraceModal } from "./ConsoAmendmentTraceModal";
import { ConsoMissingModal } from "./ConsoMissingModal";
import { formatGstPeriodDisplay } from "../../../shared/utils/monthPeriodParser";
import type { PackagePrompt as Prompt } from "../annualPackageApi";

export function PackagePrompt(props: Parameters<typeof PackagePromptContent>[0]) {
  return <WorkflowWaitingContext.Provider value={!props.busy}><PackagePromptContent {...props} /></WorkflowWaitingContext.Provider>;
}

function PackagePromptContent({ jobId, prompt, busy, onAction, onImport, onUploadTable8a }: { jobId: string; prompt: Prompt; busy: boolean; onAction: (action: string, selectedParts?: string[]) => void; onImport: () => void; onUploadTable8a: (files: File[]) => Promise<void> }) {
  if (prompt.kind === "gstr9_missing") return <Gstr9Missing jobId={jobId} prompt={prompt} busy={busy} onAction={onAction} />;
  if (prompt.kind === "gstr9_8a_parts") return <Table8AParts prompt={prompt} busy={busy} onAction={onAction} />;
  if (prompt.kind === "conso" && prompt.input_prompt) return <div inert={busy || undefined}><ConsoAmendmentTraceModal prompt={prompt.input_prompt} onAction={onAction} onClose={() => onAction("cancel")} /></div>;
  if (prompt.kind === "conso" && prompt.missing_payload) return <ConsoMissingModal missingPayload={prompt.missing_payload} message={prompt.message} availableActions={prompt.available_actions} isBusy={busy} onImportFolder={onImport} onAction={onAction} onClose={() => { if (!busy) onAction("cancel"); }} />;
  return <PackageDecision prompt={prompt} busy={busy} onAction={onAction} onImport={onImport} onUploadTable8a={onUploadTable8a} />;
}

function Gstr9Missing({ jobId, prompt, busy, onAction }: { jobId: string; prompt: Prompt; busy: boolean; onAction: (action: string) => void }) {
  const [files, setFiles] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [uploading, setUploading] = useState(false);
  const ref = useModalAccessibility<HTMLElement>({ onClose: () => { if (!busy && !uploading) onAction("proceed"); }, closeOnEscape: !busy && !uploading });
  const fields = [["summary_pdf", "GSTR-9 system-computed PDF"], ["draft_pdf", "Draft GSTR-9 PDF"]];
  return <div className="client-modal-backdrop overview-modal-backdrop"><section ref={ref} className="client-modal overview-modal package-prompt-modal" role="dialog" aria-modal="true" aria-label="GSTR-9 PDFs required" tabIndex={-1}>
    <WorkflowWaitingStatus /><h2>GSTR-9 PDFs required</h2><p>Choose the missing PDFs, download them, or continue with the other outputs.</p>
    {fields.filter(([kind]) => prompt.missing_pdfs?.includes(kind)).map(([kind, label]) => <div key={kind}>
      <p>{label}</p><FileSelector ariaLabel={label} accept=".pdf" allowedExtensions={[".pdf"]} files={files[kind] ? [{ id: kind, label: files[kind] }] : []} placeholder="Drop a PDF here or browse" disabled={busy || uploading || Boolean(files[kind])} allowRemove={false} onUploadFiles={async chosen => { setUploading(true); try { await uploadGstr9Pdf(jobId, prompt.id, kind, chosen[0]); setFiles(previous => ({ ...previous, [kind]: chosen[0].name })); } finally { setUploading(false); } }} onRemoveFile={() => undefined} onError={setError} />
    </div>)}
    {error ? <p role="alert">{error}</p> : null}
    <div className="package-chips package-prompt-actions"><button type="button" disabled={busy || uploading} onClick={() => onAction("download_all")}>Download missing PDFs</button><button type="button" className="package-prompt-actions__primary" disabled={busy || uploading} onClick={() => onAction("proceed")}>Continue without missing PDFs</button></div>
  </section></div>;
}

const sizeFormat = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });
const dateFormat = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "2-digit", year: "numeric" });

/** Several saved Table 8A files: the user picks the parts of one Table 8A by the IDs the backend offered. */
function Table8AParts({ prompt, busy, onAction }: { prompt: Prompt; busy: boolean; onAction: (action: string, selectedParts?: string[]) => void }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const ref = useModalAccessibility<HTMLElement>({ onClose: () => { if (!busy) onAction("skip"); }, closeOnEscape: !busy });
  const toggle = (id: string) => setChosen(previous => previous.includes(id) ? previous.filter(item => item !== id) : [...previous, id]);
  return <div className="client-modal-backdrop overview-modal-backdrop"><section ref={ref} className="client-modal overview-modal package-prompt-modal" role="dialog" aria-modal="true" aria-labelledby="package-8a-title" tabIndex={-1}>
    <WorkflowWaitingStatus /><h2 id="package-8a-title">Choose Table 8A parts</h2><p>{prompt.message}</p>
    <fieldset className="package-part-options" disabled={busy}><legend>Saved Table 8A files, newest first</legend>
      {(prompt.files ?? []).map(file => <label key={file.id} className="package-part-option">
        <input type="checkbox" checked={chosen.includes(file.id)} onChange={() => toggle(file.id)} />
        <span className="package-part-option__name" title={file.name}>{file.name}</span>
        <span className="package-part-option__meta">{sizeFormat.format(file.size / (1024 * 1024))} MB · {dateFormat.format(new Date(file.modified_ns / 1e6))}</span>
      </label>)}
    </fieldset>
    <div className="package-chips"><button type="button" disabled={busy || chosen.length === 0} onClick={() => onAction("use_selected", chosen)}>Use selected parts</button><button type="button" disabled={busy} onClick={() => onAction("skip")}>Continue without Table 8A</button></div>
  </section></div>;
}

function PackageDecision({ prompt, busy, onAction, onImport, onUploadTable8a }: { prompt: Prompt; busy: boolean; onAction: (action: string) => void; onImport: () => void; onUploadTable8a: (files: File[]) => Promise<void> }) {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const reco = prompt.kind === "reco_missing_2b" || prompt.kind === "reco_missing_8a";
  const disabled = busy || uploading;
  const ref = useModalAccessibility<HTMLElement>({ onClose: () => { if (!disabled) onAction(reco ? "proceed" : "cancel"); }, closeOnEscape: !disabled });
  const labels: Record<string, string> = { download_all: "Download missing and continue", proceed: "Continue with available files", cancel: "Cancel", retry_login: "Retry GST login", skip_portal: "Skip remaining portal downloads" };
  if (reco) Object.assign(labels, { download_2b: "Download missing 2B", download_8a: "Download Table 8A", recheck_2b: "Recheck files", check_8a: "Recheck saved files", proceed: "Leave Reco pending" });
  return <div className="client-modal-backdrop overview-modal-backdrop package-decision-backdrop"><section ref={ref} className="client-modal overview-modal package-prompt-modal package-decision" role="dialog" aria-modal="true" aria-label="Package needs attention" tabIndex={-1}>
    <header>
      <WorkflowWaitingStatus />
      <h2>{reco ? "8A vs 2B needs files" : prompt.kind === "login" ? "GST login required" : "Missing returns"}</h2>
    </header>
    <div className="package-decision__details" role="region" aria-label="Package details" tabIndex={0}>
      <p>{prompt.message || "Download missing or corrupt returns, or continue with the available files."}</p>
      {prompt.kind === "raw_missing" && <p>Continuing with available files skips missing inputs and portal downloads for the rest of this run.</p>}
      {Object.entries(prompt.missing_payload ?? {}).map(([label, periods]) => <p key={label}><strong>{label}</strong>: {(periods ?? []).map(formatGstPeriodDisplay).join(", ")}</p>)}
      {prompt.kind === "reco_missing_8a" ? <FileSelector ariaLabel="Table 8A files" accept=".xlsx,.zip" allowedExtensions={[".xlsx", ".zip"]} files={[]} placeholder="Import Table 8A Excel or ZIP" multiple disabled={disabled} onUploadFiles={async files => {
        setUploading(true); setError("");
        try { await onUploadTable8a(files); } finally { setUploading(false); }
      }} onRemoveFile={() => undefined} onError={setError} /> : null}
      {error ? <p role="alert">{error}</p> : null}
    </div>
    <div className="package-chips">
      {prompt.kind === "reco_missing_2b" ? <button type="button" disabled={disabled} onClick={onImport}>Import 2B files</button> : null}
      {prompt.available_actions.map(action => <button key={action} type="button" disabled={disabled} onClick={() => onAction(action)}>{labels[action] ?? action}</button>)}
    </div>
  </section></div>;
}
