import { useEffect, useState } from "react";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { activityAction, openActivity } from "./activityApi";
import type { ActivityRecord } from "./activityRecords";
import { BatchApprovalDialog, SingleApprovalSummary } from "./ActivityApprovalReview";
import { McpAccessApprovalDialog, type McpAccessChoice } from "./McpAccessApproval";
import { PurchaseRegisterSelection } from "./PurchaseRegisterSelection";

function formatEta(seconds: number) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "Estd. ETA: calculating...";
  const rounded = Math.max(1, Math.ceil(seconds));
  if (rounded < 60) return `Estd. ETA: ${rounded}s`;
  const minutes = Math.floor(rounded / 60);
  const remainder = rounded % 60;
  return remainder ? `Estd. ETA: ${minutes}m ${remainder}s` : `Estd. ETA: ${minutes}m`;
}

function activityEta(item: ActivityRecord, now: number) {
  if (item.status !== "running" || item.percent <= 0 || item.percent >= 100) return "";
  const startedAt = new Date(item.started_at).getTime();
  const elapsedMs = Math.max(0, now - startedAt);
  const remainingFactor = (100 - item.percent) / item.percent;
  return formatEta((elapsedMs / 1000) * remainingFactor);
}

export function ActivityQueueTab({ items, refresh, compact = false }: { items: ActivityRecord[]; refresh: () => void; compact?: boolean }) {
  const [now, setNow] = useState(() => Date.now());
  const [reviewingId, setReviewingId] = useState("");
  const [mcpReviewingId, setMcpReviewingId] = useState("");
  const [busyId, setBusyId] = useState("");
  const [actionError, setActionError] = useState({ activityId: "", message: "" });
  const etaById = new Map(items.map((item) => [item.activity_id, activityEta(item, now)]));

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const runAction = async (
    item: ActivityRecord,
    action: "approve" | "reject" | "cancel" | "retry",
    choice?: McpAccessChoice,
  ) => {
    setBusyId(item.activity_id);
    setActionError({ activityId: "", message: "" });
    try {
      const response = await activityAction(item.activity_id, action, choice);
      if (response.result?.approval_status === "pending") {
        setActionError({
          activityId: item.activity_id,
          message: response.result.message || "This request still needs approval.",
        });
        refresh();
        return;
      }
      if (response.result?.status === "failed" || (
        response.result?.status === "cancelled" && action !== "cancel" && action !== "reject"
      )) {
        setActionError({
          activityId: item.activity_id,
          message: response.result.message || "Fulminate could not complete that action.",
        });
        refresh();
        return;
      }
      setReviewingId("");
      setMcpReviewingId("");
      refresh();
    } catch (cause) {
      setActionError({
        activityId: item.activity_id,
        message: cause instanceof Error && cause.message ? cause.message : "Fulminate could not complete that action. Refresh and try again.",
      });
    } finally {
      setBusyId("");
    }
  };

  const openResult = async (item: ActivityRecord, target: "file" | "folder") => {
    setBusyId(item.activity_id);
    setActionError({ activityId: "", message: "" });
    try { await openActivity(item.activity_id, target, item.client_id); }
    catch (cause) {
      setActionError({ activityId: item.activity_id, message: cause instanceof Error ? cause.message : "Could not open this result." });
    } finally { setBusyId(""); }
  };

  return (
    <div className="activity-list">
      {!items.length ? <p className="activity-empty">No activity in this session.</p> : null}
      {items.map((item) => (
        <article className={`activity-item activity-item--${item.status}`} key={item.activity_id}>
          <header>
            <div>
              <strong>{item.title}</strong>
              <span>{item.source_label || (!compact ? item.safe_client_label || (item.client_scope === "other_client" ? "Another client" : item.client_scope === "global" ? "Global" : "Current client") : "")}</span>
            </div>
            {!compact ? <em>{item.status.replace("_", " ")}</em> : null}
          </header>
          <div className="activity-progress"><span style={{ width: `${item.percent}%` }} /></div>
          <p>{compact ? item.latest_message || "Waiting..." : item.latest_message || "Waiting for progress..."}</p>
          {item.approval_review?.target_count === 1 ? <SingleApprovalSummary review={item.approval_review} now={now} approvalPending={item.can_approve} /> : null}
          {!compact && item.outcomes.length ? (
            <details className="activity-outcomes" open={item.status === "failed" || item.status === "completed_with_issues"}>
              <summary>Period results ({item.outcomes.reduce((total, outcome) => total + outcome.count, 0)})</summary>
              {item.outcomes.map((outcome) => (
                <p key={`${outcome.client_id}:${outcome.artifact}:${outcome.status}:${outcome.error_code}:${outcome.periods.join(",")}`}>
                  <strong>{outcome.status.replace(/_/g, " ")}</strong>: {outcome.artifact} · {outcome.periods.join(", ")}
                  {outcome.message ? ` — ${outcome.message}` : ""}
                </p>
              ))}
            </details>
          ) : null}
          {etaById.get(item.activity_id) ? <p className="activity-eta">{etaById.get(item.activity_id)}</p> : null}
          <time title={`Started ${new Date(item.started_at).toLocaleString()}`}>
            Updated {new Date(item.updated_at).toLocaleString()}
          </time>
          {item.messages.length > 1 ? <details><summary>Progress log</summary>{item.messages.map((message, index) => <p key={index}>{message}</p>)}</details> : null}
          {!isRemoteBrowser() && item.source_type === "task" && item.status === "action_required"
            && item.latest_message === "Select the purchase register in Fulminate."
            ? <PurchaseRegisterSelection taskId={item.source_job_id} refresh={refresh} /> : null}
          <footer>
            {item.can_approve && item.approval_review?.source === "mcp" ? <button type="button" disabled={busyId === item.activity_id || new Date(item.approval_review.expires_at).getTime() <= now} onClick={() => setMcpReviewingId(item.activity_id)}>Review access</button> : null}
            {item.can_approve && item.approval_review?.source !== "mcp" && item.approval_review?.target_count === 1 ? <button type="button" disabled={busyId === item.activity_id || new Date(item.approval_review.expires_at).getTime() <= now} onClick={() => void runAction(item, "approve")}>Approve</button> : null}
            {item.can_reject && item.approval_review?.target_count === 1 ? <button type="button" disabled={busyId === item.activity_id} onClick={() => void runAction(item, "reject")}>Reject</button> : null}
            {item.can_approve && (item.approval_review?.target_count ?? 0) > 1 ? <button type="button" onClick={() => setReviewingId(item.activity_id)}>Review {item.approval_review?.target_count} clients</button> : null}
            {item.can_cancel ? <button type="button" disabled={busyId === item.activity_id} onClick={() => void runAction(item, "cancel")}>{["conso", "reco", "annual_package"].includes(item.source_type) ? "Cancel Run" : "Cancel"}</button> : null}
            {item.can_retry ? <button type="button" disabled={busyId === item.activity_id} onClick={() => void runAction(item, "retry")}>Retry</button> : null}
            {item.can_open_file ? <button type="button" disabled={busyId === item.activity_id} onClick={() => void openResult(item, "file")}>{isRemoteBrowser() ? "Download" : "Open File"}</button> : null}
            {item.can_open_folder ? <button type="button" disabled={busyId === item.activity_id} onClick={() => void openResult(item, "folder")}>Open Folder</button> : null}
          </footer>
          {actionError.activityId === item.activity_id ? <p className="activity-action-error" role="alert">{actionError.message}</p> : null}
          {reviewingId === item.activity_id && item.approval_review ? (
            <BatchApprovalDialog
              review={item.approval_review}
              now={now}
              busy={busyId === item.activity_id}
              onClose={() => setReviewingId("")}
              onApprove={() => void runAction(item, "approve")}
              onReject={() => void runAction(item, "reject")}
            />
          ) : null}
          {mcpReviewingId === item.activity_id && item.approval_review ? (
            <McpAccessApprovalDialog
              review={item.approval_review}
              busy={busyId === item.activity_id}
              error={actionError.activityId === item.activity_id ? actionError.message : ""}
              onDismiss={() => setMcpReviewingId("")}
              onApprove={(choice) => void runAction(item, "approve", choice)}
              onReject={() => void runAction(item, "reject")}
            />
          ) : null}
        </article>
      ))}
    </div>
  );
}
