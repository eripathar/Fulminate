import { useEffect, useRef } from "react";
import { ModalEntrance } from "../../shared/components/ModalEntrance";
import { formatCompactPeriodDisplay } from "../../shared/utils/monthPeriodParser";
import type { ApprovalReview } from "./activityRecords";

function remainingLabel(expiresAt: string, now: number, approvalPending = true) {
  if (!approvalPending) return "Approval recorded";
  const seconds = Math.max(0, Math.ceil((new Date(expiresAt).getTime() - now) / 1000));
  if (!seconds) return "Approval expired";
  const minutes = Math.floor(seconds / 60);
  return `Expires in ${minutes}:${String(seconds % 60).padStart(2, "0")}`;
}

function displayLabel(value: string) {
  return value.split("_").join(" ")
    .replace(/\bGst\b/g, "GST")
    .replace(/\bJson\b/g, "JSON")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function ReviewFacts({ review }: { review: ApprovalReview }) {
  return (
    <dl className="activity-approval__facts">
      <div><dt>Portal</dt><dd>{review.targets[0]?.portal_type || "Local"}</dd></div>
      <div><dt>{review.periods.length === 1 ? "Period" : "Periods"}</dt><dd>{review.periods.map(formatCompactPeriodDisplay).join(", ") || "Not applicable"}</dd></div>
      <div><dt>{review.artifact_labels.length === 1 ? "File" : "Files"}</dt><dd>{review.artifact_labels.map(displayLabel).join(", ") || "No files"}</dd></div>
      {review.overwrite_policy ? <div><dt>Existing files</dt><dd>{displayLabel(review.overwrite_policy)}</dd></div> : null}
      {review.target_resolution_note ? <div><dt>Selection</dt><dd>{review.target_resolution_note}</dd></div> : null}
    </dl>
  );
}

export function SingleApprovalSummary({ review, now, approvalPending = true }: { review: ApprovalReview; now: number; approvalPending?: boolean }) {
  const target = review.targets[0];
  if (!target) return null;
  return (
    <section className="activity-approval" aria-label="Approval details">
      <strong title={target.client_name}>{target.client_name}</strong>
      <code>{target.identifier_type}: {target.identifier_value}</code>
      <ReviewFacts review={review} />
      <span className={approvalPending && new Date(review.expires_at).getTime() <= now ? "expired" : ""}>{remainingLabel(review.expires_at, now, approvalPending)}</span>
    </section>
  );
}

export function ApprovalReviewPanel({ review, now, onClose, onApprove, onReject, busy, error = "", isClosing = false, presentation = "dialog" }: {
  review: ApprovalReview;
  now: number;
  onClose: () => void;
  onApprove: () => void;
  onReject: () => void;
  busy: boolean;
  error?: string;
  isClosing?: boolean;
  presentation?: "dialog" | "embedded";
}) {
  const expired = new Date(review.expires_at).getTime() <= now;
  const multiple = review.target_count > 1;
  const target = review.targets[0];
  const content = (
    <>
      <header>
        <div><strong>{displayLabel(review.tool_title)}</strong><span>{review.target_count} {multiple ? "clients" : "client"}</span></div>
        {presentation === "dialog" ? <button type="button" onClick={onClose} aria-label="Close approval request">&times;</button> : null}
      </header>
      <ReviewFacts review={review} />
      <div className="activity-approval-dialog__targets" role="table" aria-label="Clients in this request">
        <div className="activity-approval-dialog__target-head" role="row">
          <span role="columnheader">Client</span><span role="columnheader">GSTIN</span>
        </div>
        {review.targets.map((target) => (
          <div className="activity-approval-dialog__target-row" role="row" key={target.client_id}>
            <strong role="cell" title={target.client_name}>{target.client_name}</strong><code role="cell">{target.identifier_value}</code>
          </div>
        ))}
      </div>
      <p className={expired ? "expired" : ""}>{remainingLabel(review.expires_at, now)}</p>
      {error ? <p className="activity-action-error" role="alert">{error}</p> : null}
      <footer>
        <button type="button" onClick={onReject} disabled={busy}>Reject</button>
        <button type="button" onClick={onApprove} disabled={busy || expired}>{multiple ? `Approve all ${review.target_count}` : "Approve"}</button>
      </footer>
    </>
  );
  if (presentation === "embedded") {
    const summary = [
      `${review.target_count} ${multiple ? "clients" : "client"}`,
      target?.portal_type || "Local",
      review.periods.map(formatCompactPeriodDisplay).join(", "),
      review.artifact_labels.map(displayLabel).join(", "),
    ].filter(Boolean).join(" · ");
    return (
      <ModalEntrance className="activity-approval-panel" enabled isClosing={isClosing} frameEnabled={false} aria-label="Approval details">
        <header>
          <div><strong>{displayLabel(review.tool_title)}</strong><span>{summary}</span></div>
        </header>
        {multiple ? (
          <div className="activity-approval-dialog__targets" role="table" aria-label="Clients in this request">
            <div className="activity-approval-dialog__target-head" role="row">
              <span role="columnheader">Client</span><span role="columnheader">GSTIN</span>
            </div>
            {review.targets.map((item) => (
              <div className="activity-approval-dialog__target-row" role="row" key={item.client_id}>
                <strong role="cell" title={item.client_name}>{item.client_name}</strong><code role="cell">{item.identifier_value}</code>
              </div>
            ))}
          </div>
        ) : target ? (
          <section className="activity-approval-panel__target" aria-label="Selected client">
            <strong title={target.client_name}>{target.client_name}</strong><code>{target.identifier_type}: {target.identifier_value}</code>
          </section>
        ) : null}
        {review.target_resolution_note ? <p className="activity-approval-panel__note">{review.target_resolution_note}</p> : null}
        <p className="activity-approval-panel__status"><span>{review.overwrite_policy ? `Existing files: ${displayLabel(review.overwrite_policy)}` : "No existing-file rule"}</span><span className={expired ? "expired" : ""}>{remainingLabel(review.expires_at, now)}</span></p>
        {error ? <p className="activity-action-error" role="alert">{error}</p> : null}
        <footer>
          <button type="button" onClick={onReject} disabled={busy}>Reject</button>
          <button type="button" onClick={onApprove} disabled={busy || expired}>{multiple ? `Approve all ${review.target_count}` : "Approve"}</button>
        </footer>
      </ModalEntrance>
    );
  }
  return (
    <ModalEntrance className="activity-approval-dialog client-modal glass-panel" enabled isClosing={isClosing} pulseEnabled>
      {content}
    </ModalEntrance>
  );
}

export function BatchApprovalDialog({ review, now, onClose, onApprove, onReject, busy }: {
  review: ApprovalReview; now: number; onClose: () => void; onApprove: () => void; onReject: () => void; busy: boolean;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => { if (dialog?.open) dialog.close(); };
  }, []);
  return (
    <dialog ref={dialogRef} className="activity-approval-dialog-host" onCancel={onClose}>
      <ApprovalReviewPanel review={review} now={now} busy={busy} onClose={onClose} onApprove={onApprove} onReject={onReject} />
    </dialog>
  );
}
