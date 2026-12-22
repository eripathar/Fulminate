import { useAppStatus } from "../../../app/status/AppStatusContext";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { pickNativeFile } from "../../../lib/native";
import { FileSelector } from "../../../shared/components/FileSelector";
import { openOutputPath } from "../../../shared/openOutputPath";
import { PurchaseRecoModal } from "../../reconciliation/components/purchase-reco/PurchaseRecoModal";
import { PurchaseRecoRunningModal } from "../../reconciliation/components/purchase-reco/PurchaseRecoStatusModal";
import { ClientBackupPanel } from "./ClientBackupModal";
import {
  commitClientWorkbook,
  createManagedClientTemplate,
  deleteManagedClientTemplate,
  inspectClientBackup,
  getClientBackupJob,
  removeStagedClientBackup,
  startClientRestoreJob,
  stopClientBackupJob,
  stageClientBackupFile,
  removeStagedClientWorkbook,
  reviewClientWorkbook,
  stageClientWorkbookFile,
  stageClientWorkbookPath,
  type ClientImportResult,
  type ClientImportReview,
  type ClientBackupSource,
  type ClientBackupSummary,
  type ClientBackupJob,
} from "../api";
import "../../../styles/purchase-modal-shell.css";
import "../../../styles/purchase-preview-tables.css";

type Props = { onClose: () => void; onImported: () => Promise<void> };
type StagedWorkbook = { stagingId: string; filename: string; sourcePath?: string; cleanupId?: string };
type ManagedTemplateCleanup = { cleanupId: string; filename: string };

function formatImportIssue(code: string) {
  const labels: Record<string, string> = {
    PARTIAL_GST_LOGIN: "GST login not imported: username, password, and GSTIN are all required.",
    PARTIAL_IT_LOGIN: "IT login not imported: username, password, and PAN are all required.",
    PARTIAL_TDS_LOGIN: "TDS login not imported: username, password, and TAN are all required.",
    INVALID_GST_IDENTIFIER: "GSTIN is invalid.",
    INVALID_IT_IDENTIFIER: "IT PAN is invalid. Use the 10-character PAN, or provide a GSTIN so its PAN can be used.",
    INVALID_TDS_IDENTIFIER: "TDS TAN is invalid. Use the 10-character TAN.",
    NAME_REQUIRED: "Client name is required.",
    IDENTITY_PARTIAL_MATCH: "This GST login partly matches an existing client. Check the Client ID, GST username, and GSTIN before importing.",
    IDENTITY_CONFLICT: "The supplied client details point to different existing clients. Correct the Client ID, GST username, or GSTIN.",
    DUPLICATE_PORTAL_USERNAME: "This portal username is already used by another client. Confirm only if both records should remain.",
    DUPLICATE_PORTAL_IDENTIFIER: "This portal identifier is already used by another client. Confirm only if both records should remain.",
  };
  return labels[code] ?? code.replace(/_/g, " ");
}

function formatImportIssues(codes: string[]) {
  const uniqueCodes = [...new Set(codes)];
  const hasUsername = uniqueCodes.includes("DUPLICATE_PORTAL_USERNAME");
  const hasIdentifier = uniqueCodes.includes("DUPLICATE_PORTAL_IDENTIFIER");
  const messages: string[] = [];
  if (hasUsername && hasIdentifier) {
    messages.push("This portal username and identifier are already used by another client. Confirm only if both records should remain.");
  }
  messages.push(
    ...uniqueCodes
      .filter((code) => !(hasUsername && hasIdentifier && (code === "DUPLICATE_PORTAL_USERNAME" || code === "DUPLICATE_PORTAL_IDENTIFIER")))
      .map(formatImportIssue),
  );
  return messages.join(" ");
}

export function ClientDataModal({ onClose, onImported }: Props) {
  const [staged, setStaged] = useState<StagedWorkbook | null>(null);
  const [review, setReview] = useState<ClientImportReview | null>(null);
  const [result, setResult] = useState<ClientImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const { pushNotification } = useAppStatus();
  const [error, setError] = useState("");
  const [templateCleanup, setTemplateCleanup] = useState<ManagedTemplateCleanup | null>(null);
  const [restoreSource, setRestoreSource] = useState<ClientBackupSource | null>(null);
  const [restoreFilename, setRestoreFilename] = useState("");
  const [inspection, setInspection] = useState<ClientBackupSummary | null>(null);
  const [collision, setCollision] = useState<"stop" | "merge" | "overwrite">("stop");
  const [restoreCredentials, setRestoreCredentials] = useState(false);
  const [restoreJob, setRestoreJob] = useState<ClientBackupJob | null>(null);
  const [isStoppingRestore, setIsStoppingRestore] = useState(false);

  useEffect(() => () => {
    if (staged?.stagingId) void removeStagedClientWorkbook(staged.stagingId).catch(() => undefined);
  }, [staged?.stagingId]);

  useEffect(() => () => {
    if (restoreSource?.stagingId) void removeStagedClientBackup(restoreSource.stagingId).catch(() => undefined);
  }, [restoreSource?.stagingId]);

  useEffect(() => {
    if (!restoreJob || !["queued", "running", "cancelling"].includes(restoreJob.status)) return;
    let disposed = false;
    const poll = async () => {
      try {
        const next = await getClientBackupJob(restoreJob.jobId);
        if (disposed) return;
        if (next.status === "succeeded") {
          await onImported();
          if (!disposed) { setRestoreJob(null); setIsStoppingRestore(false); setRestoreSource(null); setRestoreFilename(""); setInspection(null); }
          return;
        }
        if (next.status === "failed") { setError(next.error || "Restore failed."); setRestoreJob(null); setIsStoppingRestore(false); return; }
        if (next.status === "cancelled") { setRestoreJob(null); setIsStoppingRestore(false); return; }
        setRestoreJob(next);
      } catch (caught) {
        if (!disposed) { setError(caught instanceof Error ? caught.message : "Could not check restore progress."); setRestoreJob(null); setIsStoppingRestore(false); }
      }
    };
    const timer = window.setInterval(() => void poll(), 700);
    void poll();
    return () => { disposed = true; window.clearInterval(timer); };
  }, [restoreJob?.jobId, restoreJob?.status, onImported]);

  async function replaceStaged(next: StagedWorkbook) {
    if (staged?.stagingId) await removeStagedClientWorkbook(staged.stagingId).catch(() => undefined);
    setStaged(next);
    setReview(null);
    setResult(null);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Client workbook operation failed."); }
    finally { setBusy(false); }
  }

  async function createTemplate() {
    await run(async () => {
      const created = await createManagedClientTemplate();
      const stagedTemplate = await stageClientWorkbookPath(created.stored_path);
      await replaceStaged({
        ...stagedTemplate,
        sourcePath: created.stored_path,
        cleanupId: created.cleanup_id,
      });
      await openOutputPath(created.stored_path, "");
    });
  }

  async function reviewStagedWorkbook() {
    if (!staged) return;
    await run(async () => {
      const current = staged.sourcePath
        ? { ...(await stageClientWorkbookPath(staged.sourcePath)), sourcePath: staged.sourcePath, cleanupId: staged.cleanupId }
        : staged;
      if (current.stagingId !== staged.stagingId) {
        await removeStagedClientWorkbook(staged.stagingId).catch(() => undefined);
        setStaged(current);
      }
      setReview(await reviewClientWorkbook(current.stagingId));
    });
  }

  async function inspectRestoreSource(source: ClientBackupSource, filename: string) {
    if (restoreSource?.stagingId) await removeStagedClientBackup(restoreSource.stagingId).catch(() => undefined);
    setRestoreSource(source);
    setRestoreFilename(filename);
    setInspection(await inspectClientBackup(source));
    setRestoreCredentials(false);
  }

  async function selectImportOrBackupPath(path: string) {
    if (path.toLowerCase().endsWith(".zip")) {
      if (staged) {
        await removeStagedClientWorkbook(staged.stagingId).catch(() => undefined);
        setStaged(null);
      }
      await inspectRestoreSource({ sourcePath: path }, path.split(/[\\/]/).pop() || "Fulminate_Backup_Timeline.zip");
      return;
    }
    const next = await stageClientWorkbookPath(path);
    if (restoreSource?.stagingId) await removeStagedClientBackup(restoreSource.stagingId).catch(() => undefined);
    setRestoreSource(null); setRestoreFilename(""); setInspection(null);
    await replaceStaged(next);
  }

  async function selectImportOrBackupFile(file: File) {
    if (file.name.toLowerCase().endsWith(".zip")) {
      if (staged) {
        await removeStagedClientWorkbook(staged.stagingId).catch(() => undefined);
        setStaged(null);
      }
      const uploaded = await stageClientBackupFile(file);
      await inspectRestoreSource({ stagingId: uploaded.stagingId }, uploaded.filename);
      return;
    }
    const next = await stageClientWorkbookFile(file);
    if (restoreSource?.stagingId) await removeStagedClientBackup(restoreSource.stagingId).catch(() => undefined);
    setRestoreSource(null); setRestoreFilename(""); setInspection(null);
    await replaceStaged(next);
  }

  async function restoreBackup() {
    if (!restoreSource || !inspection) return;
    await run(async () => {
      if (restoreCredentials && !window.confirm("Restore saved portal logins and update matching credentials from this trusted backup?")) return;
      setRestoreJob(await startClientRestoreJob(restoreSource, collision, restoreCredentials));
    });
  }

  async function commit(mode: "all" | "valid_rows") {
    if (!review) return;
    await run(async () => {
      const completed = await commitClientWorkbook(review, mode);
      const cleanup = staged?.cleanupId ? { cleanupId: staged.cleanupId, filename: staged.filename } : null;
      setResult(completed);
      setStaged(null);
      setReview(null);
      setTemplateCleanup(cleanup);
      await onImported();
    });
  }

  async function deleteGeneratedTemplate() {
    if (!templateCleanup) return;
    await run(async () => {
      await deleteManagedClientTemplate(templateCleanup.cleanupId);
      setTemplateCleanup(null);
    });
  }

  const invalidRows = review?.rows.filter((row) => row.errors.length).map((row) => row.row_number) ?? [];
  const importablePortalTypes = review?.rows
    .filter((row) => !row.errors.length && row.action !== "already_imported")
    .flatMap((row) => row.portal_types) ?? [];
  const portalCountText = review ? (["GST", "IT", "TDS"] as const)
    .map((portal) => {
      const count = importablePortalTypes.filter((portalType) => portalType === portal).length;
      return `${count} ${portal} login${count === 1 ? "" : "s"}`;
    })
    .join(" · ") : "";
  const actions = result ? (
    <>
      <button className="purchase-button purchase-button--ghost" type="button" onClick={() => setResult(null)}>Import another workbook</button>
      <button className="purchase-button purchase-button--primary" type="button" onClick={onClose}>Done</button>
    </>
  ) : review ? (
    <>
      {invalidRows.length ? (
        <>
          <button className="purchase-button purchase-button--ghost" type="button" onClick={onClose}>I will correct and come back</button>
          <button className="purchase-button purchase-button--primary" type="button" disabled={busy || review.summary.valid === 0} onClick={() => void commit("valid_rows")}>Import remaining</button>
        </>
      ) : (
        <>
          <button className="purchase-button purchase-button--ghost" type="button" onClick={() => setReview(null)}>Back</button>
          <button className="purchase-button purchase-button--primary" type="button" disabled={busy} onClick={() => void commit("all")}>Import all</button>
        </>
      )}
    </>
  ) : null;

  return (
    <>
      <PurchaseRecoModal title="Manage clients" hideTitle subtitle="Import, restore, export, or back up client data." width="compact" className="client-data-modal" backdropClassName="client-data-modal-backdrop" eyebrowText="Manage clients" onClose={onClose} actions={actions}>
        <div className="preco-tally">
        {error ? <div className="purchase-inline-error">{error}</div> : null}
        {busy ? <div className="purchase-inline-note">Processing client workbook...</div> : null}
        {result ? (
          <div className="purchase-inline-note">
            Created {result.created_count}, updated {result.updated_count}, skipped {result.skipped_count}, already imported {result.already_imported_count}.
          </div>
        ) : review ? (
          <div className="preco-tally__stack">
            <p className="preco-tally__status">{review.filename}</p>
            <p>Will import: {portalCountText}</p>
            <p>Create {review.summary.create} · Update {review.summary.update} · Already imported {review.summary.already_imported} · Warnings {review.summary.warnings}</p>
            {invalidRows.length ? (
              <div className="purchase-inline-error">
                <strong>{invalidRows.length} invalid {invalidRows.length === 1 ? "row is" : "rows are"} present.</strong><br />
                Rows {invalidRows.join(", ")} are invalid.
              </div>
            ) : <div className="purchase-inline-note">All reviewed rows are valid.</div>}
            {review.rows.filter((row) => row.errors.length || row.warnings.length).map((row) => (
              <details key={row.row_number}>
                <summary>Row {row.row_number} · {row.errors.length ? "Invalid" : "Warning"}</summary>
                <p>{formatImportIssues([...row.errors, ...row.warnings])}</p>
              </details>
            ))}
          </div>
        ) : (
          <div className="client-data-modal__sections">
            <section className="client-data-modal__section" aria-labelledby="client-data-import-title">
              <h3 id="client-data-import-title" className="client-data-modal__section-title">Import / restore</h3>
              <FileSelector
                ariaLabel="Excel workbook or Backup ZIP" accept=".xlsx,.xls,.zip" allowedExtensions={[".xlsx", ".xls", ".zip"]}
                files={staged ? [{ id: staged.stagingId, label: staged.filename }] : restoreFilename ? [{ id: restoreSource?.stagingId || restoreSource?.sourcePath || "backup", label: restoreFilename }] : []}
                placeholder="Paste / drop Excel or Backup ZIP" disabled={busy}
                onBrowse={async () => {
                  const path = await pickNativeFile({ title: "Select Excel workbook or Backup ZIP", extensions: ["xlsx", "xls", "zip"], filterName: "Excel workbook or Backup ZIP" });
                  if (typeof path !== "string") return false;
                  await selectImportOrBackupPath(path);
                  return true;
                }}
                onUploadFiles={async (files) => { if (files[0]) await selectImportOrBackupFile(files[0]); }}
                onSelectExistingPath={selectImportOrBackupPath}
                onRemoveFile={() => {
                  if (staged) void removeStagedClientWorkbook(staged.stagingId);
                  if (restoreSource?.stagingId) void removeStagedClientBackup(restoreSource.stagingId);
                  setStaged(null); setRestoreSource(null); setRestoreFilename(""); setInspection(null);
                }}
                onError={(message) => { setError(message); if (message) pushNotification(message, { severity: "error" }); }}
              />
              <div className="client-data-modal__section-actions">
                <button className="purchase-button purchase-button--ghost" type="button" title="Import template for bulk import." disabled={busy} onClick={() => void createTemplate()}>Template</button>
                <button className="purchase-button purchase-button--ghost" type="button" disabled={busy || (!staged && !inspection)} onClick={() => void (inspection ? restoreBackup() : reviewStagedWorkbook())}>{inspection ? "Restore" : "Review & Continue"}</button>
              </div>
              {inspection ? <div className="client-backup-modal__restore-review">
                <p>{inspection.client_count} clients · passwords {inspection.passwords_included ? "available" : "not included"}</p>
                <label className="client-backup-modal__restore-option">Folder conflict <select value={collision} onChange={(event) => setCollision(event.target.value as "stop" | "merge" | "overwrite")}><option value="stop">Stop</option><option value="merge">Merge</option><option value="overwrite">Overwrite</option></select></label>
                <label><input type="checkbox" disabled={!inspection.passwords_included} checked={restoreCredentials} onChange={(event) => setRestoreCredentials(event.target.checked)} /> Restore saved portal logins and update matching credentials</label>
              </div> : null}
            </section>
            <div className="client-data-modal__divider" />
            <ClientBackupPanel onError={setError} />
          </div>
        )}
        </div>
      </PurchaseRecoModal>
      {templateCleanup ? (
        <PurchaseRecoModal
          title="Keep template"
          subtitle="Client import completed"
          width="compact"
          showEyebrow={false}
          className="client-export-confirm-modal"
          onClose={() => setTemplateCleanup(null)}
          actions={(
            <>
              <button className="purchase-button purchase-button--ghost" type="button" onClick={() => setTemplateCleanup(null)}>Keep template</button>
              <button className="purchase-button purchase-button--ghost" type="button" onClick={() => void deleteGeneratedTemplate()}>Delete template</button>
            </>
          )}
        >
          <div className="purchase-inline-note" role="status">
            Keep {templateCleanup.filename} in Downloads/Imports, or delete it now?
          </div>
        </PurchaseRecoModal>
      ) : null}
      {restoreJob ? createPortal(<PurchaseRecoRunningModal title="Restoring clients" statusLine={restoreJob.message} isStopping={isStoppingRestore} onStop={async () => { setIsStoppingRestore(true); await stopClientBackupJob(restoreJob.jobId); }} />, document.body) : null}
    </>
  );
}
