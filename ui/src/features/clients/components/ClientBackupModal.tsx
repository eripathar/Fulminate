import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { UserPen } from "lucide-react";
import { isTauri, pickSaveFilePath } from "../../../lib/native";
import { downloadClientBackupJob, fetchClients, getClientBackupJob, startClientBackupJob, stopClientBackupJob, type ClientBackupJob } from "../api";
import type { ClientRecord } from "../records";
import { ClientSelectionModal } from "./ClientSelectionModal";
import { PurchaseRecoRunningModal } from "../../reconciliation/components/purchase-reco/PurchaseRecoStatusModal";
import "../../../styles/client-backup-modal.css";

type Props = { onError: (message: string) => void };

function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/** The export portion of the single Manage Clients dialog. */
export function ClientBackupPanel({ onError }: Props) {
  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [mode, setMode] = useState<"excel" | "folder">("folder");
  const [passwords, setPasswords] = useState(false);
  const [busy, setBusy] = useState(false);
  const [selectingClients, setSelectingClients] = useState(false);
  const [running, setRunning] = useState<ClientBackupJob | null>(null);
  const [isStopping, setIsStopping] = useState(false);

  const loadClients = async () => {
    onError("");
    try { setClients((await fetchClients()).clients); }
    catch (caught) { onError(caught instanceof Error ? caught.message : "Could not load clients."); }
  };
  useEffect(() => { void loadClients(); }, []);

  useEffect(() => {
    if (!running || !["queued", "running", "cancelling"].includes(running.status)) return;
    let disposed = false;
    const poll = async () => {
      try {
        const next = await getClientBackupJob(running.jobId);
        if (disposed) return;
        if (next.status === "succeeded") {
          if (!isTauri()) download(await downloadClientBackupJob(next.jobId), `Fulminate_Backup_Timeline.${mode === "folder" ? "zip" : "xlsx"}`);
          setRunning(null); setIsStopping(false); return;
        }
        if (next.status === "failed") { onError(next.error || "Backup failed."); setRunning(null); setIsStopping(false); return; }
        if (next.status === "cancelled") { setRunning(null); setIsStopping(false); return; }
        setRunning(next);
      } catch (caught) {
        if (!disposed) { onError(caught instanceof Error ? caught.message : "Could not check backup progress."); setRunning(null); setIsStopping(false); }
      }
    };
    const timer = window.setInterval(() => void poll(), 700);
    void poll();
    return () => { disposed = true; window.clearInterval(timer); };
  }, [running?.jobId, running?.status, mode, onError]);

  const create = async () => {
    setBusy(true); onError("");
    try {
      if (!selected.length) throw new Error("Select at least one client.");
      if (passwords && !window.confirm(`This backup contains plaintext passwords for ${selected.length} clients. Continue?`)) return;
      const extension = mode === "folder" ? "zip" : "xlsx";
      const name = `Fulminate_Backup_Timeline.${extension}`;
      const path = await pickSaveFilePath(name, mode === "folder" ? "Save complete client backup" : "Save client backup register");
      if (isTauri() && !path) return;
      setRunning(await startClientBackupJob({ clientIds: selected, mode, includePasswords: passwords, destinationPath: path ?? undefined }));
    } catch (caught) {
      onError(caught instanceof Error ? caught.message : "Backup operation failed.");
    } finally { setBusy(false); }
  };

  return <>
    <section className="client-data-modal__section client-backup-modal__section" aria-labelledby="backup-title">
      <h3 id="backup-title" className="client-data-modal__section-title">Export / backup</h3>
      <div className="client-backup-modal__selection-summary">
        <span className="client-backup-modal__field-label">Clients</span>
        <span className="client-backup-modal__selection-copy">{selected.length ? `${selected.length} client${selected.length === 1 ? "" : "s"} selected` : "No clients selected"}</span>
        <button className="client-backup-modal__change" type="button" disabled={busy || !clients.length} onClick={() => setSelectingClients(true)}><UserPen size={17} strokeWidth={2.5} aria-hidden="true" />{selected.length ? "Change" : "Choose"}</button>
      </div>
      <div className="client-backup-modal__contents" aria-label="Backup contents">
        <div className="client-backup-modal__content-options">
          <span className="client-backup-modal__included"><span aria-hidden="true">✓</span><span>Client list spreadsheet (Name, GSTIN, PAN, TDS, etc.)</span></span>
          <label><input type="checkbox" checked={mode === "folder"} onChange={(event) => setMode(event.target.checked ? "folder" : "excel")} /><span>Downloaded returns, imports, etc.</span></label>
        </div>
      </div>
      <label className="client-backup-modal__passwords"><span><input type="checkbox" checked={passwords} onChange={(event) => setPasswords(event.target.checked)} /> Include portal passwords in plaintext</span></label>
      <div className="client-backup-modal__create-action">
        <button className="purchase-button purchase-button--primary" type="button" disabled={busy || !selected.length} onClick={() => void create()}>Export ({selected.length})</button>
      </div>
    </section>
    <ClientSelectionModal open={selectingClients} clients={clients} isLoading={!clients.length} loadError="" selectedClientIds={selected} onSelectedClientIdsChange={setSelected} onDone={() => setSelectingClients(false)} onCancel={() => setSelectingClients(false)} onRetryLoad={() => void loadClients()} />
    {running ? createPortal(<PurchaseRecoRunningModal title="Backing up clients" statusLine={running.message} isStopping={isStopping} onStop={async () => { setIsStopping(true); await stopClientBackupJob(running.jobId); }} />, document.body) : null}
  </>;
}
