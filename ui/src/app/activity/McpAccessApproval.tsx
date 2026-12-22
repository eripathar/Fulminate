import { useEffect, useRef, useState, type ComponentProps } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchClients, fetchSegmentCatalog } from "../../features/clients/api";
import { ModalEntrance } from "../../shared/components/ModalEntrance";
import type { ApprovalReview } from "./activityRecords";

export type McpAccessChoice = {
  scope_kind: "client" | "segment";
  scope_id: string;
  access_level: "read" | "read_download" | "read_notices" | "read_sync_notices";
  duration: "once" | "30_minutes" | "app_session";
};

export function McpAccessApprovalDialog({
  onDismiss,
  ...props
}: ComponentProps<typeof McpAccessApproval> & { onDismiss: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => { if (dialog?.open) dialog.close(); };
  }, []);

  return createPortal(
    <dialog
      ref={dialogRef}
      className="activity-approval-dialog-host mcp-access-dialog"
      aria-label="Review MCP access"
      onCancel={(event) => {
        event.preventDefault();
        if (!props.busy) onDismiss();
      }}
    >
      <McpAccessApproval {...props} onDismiss={onDismiss} />
    </dialog>,
    document.body,
  );
}

export function McpAccessApproval({
  review, busy, error, isClosing = false, onApprove, onReject, onDismiss,
}: {
  review: ApprovalReview;
  busy: boolean;
  error?: string;
  isClosing?: boolean;
  onApprove: (choice: McpAccessChoice) => void;
  onReject: () => void;
  onDismiss?: () => void;
}) {
  const clients = useQuery({ queryKey: ["mcp-access-clients"], queryFn: fetchClients });
  const segments = useQuery({ queryKey: ["mcp-access-segments"], queryFn: fetchSegmentCatalog });
  const defaultClientId = review.target_count === 1 ? review.targets[0]?.client_id ?? "" : "";
  const [scopeKind, setScopeKind] = useState<"client" | "segment">("client");
  const [clientId, setClientId] = useState(defaultClientId);
  const [segmentId, setSegmentId] = useState("");
  useEffect(() => {
    setScopeKind("client");
    setClientId(defaultClientId);
    setSegmentId("");
  }, [defaultClientId]);
  const requiredNoticeAccess = review.tool_ref.startsWith("list_notices@")
    ? "read_notices"
    : ["fetch_notices@", "fetch_appeals@", "fetch_drc03s@"].some((toolRef) => review.tool_ref.startsWith(toolRef))
      ? "read_sync_notices"
      : "";
  const selectionReady = clients.isSuccess && segments.isSuccess;
  const submit = (form: HTMLFormElement, duration: McpAccessChoice["duration"]) => {
    const values = new FormData(form);
    const scopeKind = String(values.get("scope_kind") || "client") as McpAccessChoice["scope_kind"];
    const scopeId = String(values.get(scopeKind === "client" ? "client_id" : "segment_id") || "");
    const accessLevel = (requiredNoticeAccess || String(values.get("access_level") || "read")) as McpAccessChoice["access_level"];
    if (scopeId) onApprove({ scope_kind: scopeKind, scope_id: scopeId, access_level: accessLevel, duration });
  };
  return (
    <ModalEntrance className="client-modal glass-panel mcp-access-modal" enabled pulseEnabled isClosing={isClosing} aria-label="Allow MCP access">
      <section className="mcp-access-approval">
      <header className="client-modal__header"><h2 className="client-modal__title">🔒 Allow access from {review.requester_label || "MCP client"}?</h2></header>
      {clients.isError || segments.isError ? <p className="activity-action-error" role="alert">Could not load clients and segments.</p> : null}
      <form className="client-modal__form" onSubmit={(event) => event.preventDefault()}>
        <fieldset disabled={busy || !selectionReady}>
          <legend>Scope</legend>
          <label><input type="radio" name="scope_kind" value="client" checked={scopeKind === "client"} onChange={() => setScopeKind("client")} /> Selected client</label>
          <select name="client_id" value={clientId} onChange={(event) => setClientId(event.target.value)} aria-label="Selected client">
            <option value="">Select client…</option>
            {clients.data?.clients.map((client) => <option key={client.clientId} value={client.clientId}>{client.displayName}</option>)}
          </select>
          <label><input type="radio" name="scope_kind" value="segment" checked={scopeKind === "segment"} onChange={() => setScopeKind("segment")} /> Selected segment</label>
          <select name="segment_id" value={segmentId} onChange={(event) => setSegmentId(event.target.value)} aria-label="Selected segment">
            <option value="">Select segment…</option>
            {segments.data?.map((segment) => <option key={segment.segmentId} value={segment.segmentId}>{segment.displayName}</option>)}
          </select>
        </fieldset>
        <fieldset disabled={busy || !selectionReady}>
          <legend>Access level</legend>
          {requiredNoticeAccess === "read_notices" ? <label><input type="radio" name="access_level" value="read_notices" defaultChecked /> Read stored notices</label> : null}
          {requiredNoticeAccess === "read_sync_notices" ? <label><input type="radio" name="access_level" value="read_sync_notices" defaultChecked /> Read and sync notices</label> : null}
          {!requiredNoticeAccess ? <><label><input type="radio" name="access_level" value="read" defaultChecked /> Read existing files</label><label><input type="radio" name="access_level" value="read_download" /> Read and download returns</label></> : null}
        </fieldset>
        {error ? <p className="activity-action-error" role="alert">{error}</p> : null}
        <footer>
          {onDismiss ? <button type="button" onClick={onDismiss} disabled={busy}>Back</button> : null}
          <button type="button" onClick={onReject} disabled={busy}>No</button>
          <button type="button" onClick={(event) => submit(event.currentTarget.form!, "once")} disabled={busy || !selectionReady}>Allow once</button>
          <button type="button" onClick={(event) => submit(event.currentTarget.form!, "30_minutes")} disabled={busy || !selectionReady}>Allow for 30 mins</button>
          <button type="button" onClick={(event) => submit(event.currentTarget.form!, "app_session")} disabled={busy || !selectionReady}>Allow for this app session</button>
        </footer>
      </form>
      </section>
    </ModalEntrance>
  );
}
