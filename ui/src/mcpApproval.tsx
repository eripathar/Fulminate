import { Component, useEffect, useState, type ErrorInfo, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { activityAction, fetchTaskActivity } from "./app/activity/activityApi";
import { ApprovalReviewPanel } from "./app/activity/ActivityApprovalReview";
import { McpAccessApproval, type McpAccessChoice } from "./app/activity/McpAccessApproval";
import { activeMcpApprovalRun, closeMcpApprovalOverlay, dismissMcpApprovalOverlay, dragCurrentWindow, logMcpApprovalDiagnostic, minimizeCurrentWindow } from "./lib/native";
import { MODAL_EXIT_FADE_DURATION_MS } from "./shared/components/ModalEntrance";
import { PurchaseRegisterSelection } from "./app/activity/PurchaseRegisterSelection";
import { requestJson } from "./api/client";
import { restoreApplicationSession } from "./api/appSession";
import { readPersistedApplicationSession } from "./lib/native";

const INTERACTIVE_SELECTOR = "button, a, input, textarea, select, [data-no-drag]";

async function restoreWindowSession() {
  const token = await readPersistedApplicationSession();
  if (!token) throw new Error("No active account.");
  restoreApplicationSession(token);
  const result = await requestJson<{ role: string; expires_in_seconds: number }>("/api/app-auth/me");
  if (!restoreApplicationSession(token, result.role, result.expires_in_seconds)) throw new Error("Session expired.");
}

let sessionInitialization: Promise<void> | undefined;

class ApprovalErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, _info: ErrorInfo) {
    void logMcpApprovalDiagnostic("react-error", error.name || "error");
  }

  render() {
    return this.state.failed
      ? <main className="mcp-approval-failure"><p>Approval could not load. Close this window and use Activity Centre.</p></main>
      : this.props.children;
  }
}

function McpApprovalOverlay() {
  const [taskId, setRunId] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [isClosing, setIsClosing] = useState(false);
  const [sessionState, setSessionState] = useState<"loading" | "ready" | "failed">("loading");
  const query = useQuery({
    queryKey: ["mcp-approval-activity", taskId],
    queryFn: () => fetchTaskActivity(taskId),
    enabled: Boolean(taskId) && sessionState === "ready",
    refetchInterval: 1000,
  });
  const item = query.data?.source_job_id === taskId
    ? query.data
    : undefined;
  const needsRegister = item?.source_type === "task" && item.status === "action_required"
    && item.latest_message === "Select the purchase register in Fulminate.";
  const needsApproval = item?.can_approve && item.approval_review?.source === "mcp";

  useEffect(() => {
    let cancelled = false;
    sessionInitialization ??= restoreWindowSession();
    void sessionInitialization.then(
      () => { if (!cancelled) setSessionState("ready"); },
      () => { if (!cancelled) setSessionState("failed"); },
    );
    void activeMcpApprovalRun().then((nextRunId) => {
      setRunId(nextRunId);
      void logMcpApprovalDiagnostic("react-mounted", nextRunId ? "run-ready" : "missing-run");
    });
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);

  const close = () => {
    if (!taskId || isClosing) return;
    setIsClosing(true);
    window.setTimeout(() => void closeMcpApprovalOverlay(taskId), MODAL_EXIT_FADE_DURATION_MS);
  };

  useEffect(() => {
    if (query.isSuccess && !needsRegister && !needsApproval) close();
  }, [needsRegister, needsApproval, query.isSuccess]);

  useEffect(() => {
    if (item?.approval_review) void logMcpApprovalDiagnostic("approval-loaded", "targeted-record");
  }, [item?.activity_id]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  const runAction = async (action: "approve" | "reject", choice?: McpAccessChoice) => {
    if (!item) return;
    setBusy(true);
    setError("");
    try {
      void logMcpApprovalDiagnostic("approval-action", action);
      const response = await activityAction(item.activity_id, action, choice);
      if (response.result?.approval_status === "pending") {
        setError(response.result.message || "This request still needs approval.");
        setBusy(false);
        return;
      }
      await query.refetch();
      close();
    } catch {
      setError("Fulminate could not complete that action. Try again or close this window and use Activity later.");
      setBusy(false);
    }
  };

  const startDrag = (event: ReactMouseEvent<HTMLElement>) => {
    if (event.button !== 0) return;
    const target = event.target;
    if (target instanceof Element && target.closest(INTERACTIVE_SELECTOR)) return;
    event.preventDefault();
    void dragCurrentWindow();
  };

  if (query.isError || sessionState === "failed") {
    return <main className="mcp-approval-failure"><p>Approval could not load. Close this window and use Activity Centre.</p></main>;
  }

  if (needsRegister) {
    return <main className="mcp-approval-window" onMouseDown={startDrag}>
      <section className="mcp-purchase-register">
        <h1>Choose purchase register</h1>
        {item.safe_client_label ? <p>{item.safe_client_label}</p> : null}
        <p>Select the purchase register for this reconciliation.</p>
        <PurchaseRegisterSelection taskId={taskId} refresh={() => void query.refetch()} />
      </section>
    </main>;
  }

  if (!item?.approval_review) return <main className="mcp-approval-loading">Preparing request…</main>;

  return (
    <main className="mcp-approval-window" onMouseDown={startDrag}>
      {["fetch_returns@1", "list_notices@1", "fetch_notices@1", "fetch_appeals@1", "fetch_drc03s@1"].includes(item.approval_review.tool_ref) ? (
        <McpAccessApproval review={item.approval_review} busy={busy} error={error} isClosing={isClosing} onApprove={(choice) => void runAction("approve", choice)} onReject={() => void runAction("reject")} />
      ) : <ApprovalReviewPanel
        review={item.approval_review}
        now={now}
        busy={busy}
        error={error}
        isClosing={isClosing}
        presentation="embedded"
        onClose={close}
        onApprove={() => void runAction("approve")}
        onReject={() => void runAction("reject")}
      />}
    </main>
  );
}

export function McpApprovalApp() {
  const startDrag = (event: ReactMouseEvent<HTMLElement>) => {
    if (event.button !== 0 || event.target instanceof Element && event.target.closest("button")) return;
    event.preventDefault();
    void dragCurrentWindow();
  };

  return (
    <div className="mcp-approval-app">
      <header className="mcp-approval-titlebar" onMouseDown={startDrag}>
        <span>Fulminate request</span>
        <div>
          <button type="button" onClick={() => void minimizeCurrentWindow()} aria-label="Minimize approval">&#8722;</button>
          <button type="button" onClick={() => void dismissMcpApprovalOverlay()} aria-label="Close approval">&times;</button>
        </div>
      </header>
      <ApprovalErrorBoundary><McpApprovalOverlay /></ApprovalErrorBoundary>
    </div>
  );
}
