import { useEffect, useMemo, useRef, useState } from "react";
import { MODAL_EXIT_FADE_DURATION_MS } from "../../shared/components/ModalEntrance";
import { activityAction } from "./activityApi";
import { ApprovalReviewPanel } from "./ActivityApprovalReview";
import { McpAccessApproval, type McpAccessChoice } from "./McpAccessApproval";
import type { ActivityRecord } from "./activityRecords";
import { isScopedRemote } from "../../api/runtimeMode";
import { PurchaseRegisterSelection } from "./PurchaseRegisterSelection";

const ATTENTION_TITLE = "Approval requested · Fulminate";

export function BrowserMcpApproval({
  items,
  refresh,
}: {
  items: ActivityRecord[];
  refresh: () => void;
}) {
  const [dismissed, setDismissed] = useState<Set<string>>(() => new Set());
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [isClosing, setIsClosing] = useState(false);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const pending = useMemo(() => items
    .filter((item) => (
      ((item.can_approve && item.approval_review?.source === "mcp") ||
       (!isScopedRemote() && item.source_type === "task" && item.status === "action_required"
        && item.latest_message === "Select the purchase register in Fulminate."))
      && !dismissed.has(`${item.source_job_id}:${item.can_approve ? "approval" : "purchase_register"}`)
    ))
    .reverse()[0], [dismissed, items]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (pending && dialog && !dialog.open) dialog.showModal();
    return () => {
      if (dialog?.open) dialog.close();
    };
  }, [pending?.source_job_id, pending?.can_approve]);

  useEffect(() => {
    if (!pending) return;
    const originalTitle = document.title;
    let titleTimer = 0;
    let alertVisible = false;
    const stopFlashing = () => {
      if (titleTimer) window.clearInterval(titleTimer);
      titleTimer = 0;
      document.title = originalTitle;
    };
    const updateAttention = () => {
      if (!document.hidden && document.hasFocus()) {
        stopFlashing();
        return;
      }
      if (titleTimer) return;
      document.title = ATTENTION_TITLE;
      titleTimer = window.setInterval(() => {
        alertVisible = !alertVisible;
        document.title = alertVisible ? ATTENTION_TITLE : originalTitle;
      }, 700);
    };
    updateAttention();
    document.addEventListener("visibilitychange", updateAttention);
    window.addEventListener("focus", updateAttention);
    window.addEventListener("blur", updateAttention);
    return () => {
      document.removeEventListener("visibilitychange", updateAttention);
      window.removeEventListener("focus", updateAttention);
      window.removeEventListener("blur", updateAttention);
      stopFlashing();
    };
  }, [pending?.source_job_id]);

  useEffect(() => {
    if (!pending) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") dismiss();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [pending?.source_job_id, isClosing]);

  if (!pending) return null;

  const dismiss = () => {
    if (isClosing) return;
    const requestKey = `${pending.source_job_id}:${pending.can_approve ? "approval" : "purchase_register"}`;
    setIsClosing(true);
    window.setTimeout(() => {
      setDismissed((current) => new Set(current).add(requestKey));
      setIsClosing(false);
      setBusy(false);
      setError("");
    }, MODAL_EXIT_FADE_DURATION_MS);
  };

  const runAction = async (action: "approve" | "reject", choice?: McpAccessChoice) => {
    setBusy(true);
    setError("");
    try {
      const response = await activityAction(pending.activity_id, action, choice);
      if (response.result?.approval_status === "pending") {
        setError(response.result.message || "This request still needs approval.");
        setBusy(false);
        refresh();
        return;
      }
      dismiss();
      refresh();
    } catch {
      setError("Fulminate could not complete that action. Try again or close this request and use Activity later.");
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="activity-approval-dialog-host"
      aria-label="Fulminate approval request"
      onCancel={(event) => {
        event.preventDefault();
        dismiss();
      }}
    >
      {!pending.can_approve ? <section className="mcp-purchase-register">
        <button type="button" className="mcp-purchase-close" onClick={dismiss} aria-label="Close request">×</button>
        <h1>Choose purchase register</h1>
        {pending.safe_client_label ? <p>{pending.safe_client_label}</p> : null}
        <p>Select the purchase register for this reconciliation.</p>
        <PurchaseRegisterSelection taskId={pending.source_job_id} refresh={() => { dismiss(); refresh(); }} />
      </section> : pending.approval_review && ["fetch_returns@1", "list_notices@1", "fetch_notices@1", "fetch_appeals@1", "fetch_drc03s@1"].includes(pending.approval_review.tool_ref) ? (
        <McpAccessApproval review={pending.approval_review} busy={busy} error={error} isClosing={isClosing} onApprove={(choice) => void runAction("approve", choice)} onReject={() => void runAction("reject")} />
      ) : pending.approval_review ? <ApprovalReviewPanel
        review={pending.approval_review}
        now={now}
        busy={busy}
        error={error}
        isClosing={isClosing}
        onClose={dismiss}
        onApprove={() => void runAction("approve")}
        onReject={() => void runAction("reject")}
      /> : null}
    </dialog>
  );
}
