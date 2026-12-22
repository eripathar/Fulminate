import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, FileText } from "lucide-react";
import { WorkflowActivity } from "../../../../shared/components/WorkflowActivity";
import type { WorkflowProgress } from "../../../../shared/workflowProgress";
import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import type { RecoRunResult } from "../../records";
import { useModalAccessibility } from "../../../../shared/hooks/useModalAccessibility";
import { isRemoteBrowser } from "../../../../api/runtimeMode";
import { remoteOutputName } from "../../../../api/remoteOutputPaths";
import { formatGstPeriodSegments } from "../../../../shared/utils/monthPeriodParser";
import { Annual8aItcComparison } from "./Annual8aItcComparison";
import "../../../../styles/purchase-modal-shell.css";
import "../../../../styles/purchase-reco-status.css";

type PurchaseRecoRunningModalProps = {
  title: string;
  statusLine: string;
  logLines?: string[];
  activityTimeline?: boolean;
  progress?: WorkflowProgress | null;
  showTimers?: boolean;
  startedAt?: number;
  isStopping?: boolean;
  stopDisabled?: boolean;
  onStop?: () => Promise<void> | void;
  onRetryStatus?: () => void;
};

type PurchaseRecoSuccessModalProps = {
  config: BooksRecoUiConfig;
  result: RecoRunResult;
  logLines?: string[];
  onClose: () => void;
  onOpenFile?: () => Promise<void>;
  onOpenFolder?: () => Promise<void>;
  onSaveWorkbook?: () => Promise<void>;
  savedPath?: string | null;
  onShare?: () => void;
};

type WorkflowResultModalProps = {
  title: string;
  titleAside?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  actions: ReactNode;
};

type WorkflowRunningModalProps = PurchaseRecoRunningModalProps;
const EMPTY_LOG_LINES: string[] = [];

function formatElapsed(totalSeconds: number) {
  if (totalSeconds >= 60) {
    return `${Math.floor(totalSeconds / 60)}m ${totalSeconds % 60}s`;
  }
  return `${totalSeconds}s`;
}

function splitStatusMessage(message: string) {
  const lines = message.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  return { phase: lines[0] || "Starting workspace", details: lines.slice(1) };
}

function stageProgress(details: string[]) {
  const pairLine = details.find((line) => line.startsWith("All pairs:"));
  const match = pairLine?.match(/All pairs:\s*([\d,]+)\s*\/\s*([\d,]+)/);
  if (!match) return null;
  const completed = Number(match[1].replace(/,/g, ""));
  const total = Number(match[2].replace(/,/g, ""));
  if (!Number.isFinite(completed) || !Number.isFinite(total) || total <= 0) return null;
  return Math.max(0, Math.min(100, (completed * 100) / total));
}

export function WorkflowRunningModal({ title, statusLine, logLines = EMPTY_LOG_LINES, activityTimeline = false, progress, showTimers = false, isStopping = false, stopDisabled = false, onStop, onRetryStatus, startedAt }: WorkflowRunningModalProps) {
  const [totalStartedAt] = useState(() => startedAt ?? Date.now());
  const [phaseStartedAt, setPhaseStartedAt] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());
  const [observedLines, setObservedLines] = useState<string[]>([]);
  const modalRef = useModalAccessibility<HTMLElement>({ closeOnEscape: false });

  const status = useMemo(() => splitStatusMessage(statusLine || "Starting workspace"), [statusLine]);
  const percent = useMemo(() => stageProgress(status.details), [status.details]);
  const activityLines = observedLines;

  useEffect(() => {
    if (activityTimeline) return;
    const next = [...logLines, status.phase, ...status.details].map((line) => line.trim()).filter(Boolean);
    if (!next.length) return;
    setObservedLines((current) => {
      const merged = [...current];
      for (const line of next) if (!merged.includes(line)) merged.push(line);
      return merged.length === current.length ? current : merged.slice(-100);
    });
  }, [activityTimeline, logLines, status.phase, status.details]);

  useEffect(() => {
    const changedAt = Date.now();
    setPhaseStartedAt(changedAt);
    setNow(changedAt);
  }, [status.phase]);

  useEffect(() => {
    if (!showTimers) {
      return;
    }
    const timer = window.setInterval(() => {
      setNow(Date.now());
    }, 1000);
    return () => window.clearInterval(timer);
  }, [showTimers]);

  const phaseSeconds = Math.max(0, Math.floor((now - phaseStartedAt) / 1000));
  const totalSeconds = Math.max(0, Math.floor((now - totalStartedAt) / 1000));

  async function handleStop() {
    if (!onStop || isStopping || stopDisabled) {
      return;
    }
    await onStop();
  }

  return (
    <div className="purchase-status-backdrop">
      <section ref={modalRef} className={`purchase-status-card${activityTimeline ? " purchase-status-card--activity" : ""}`} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} aria-live={activityTimeline ? undefined : "polite"}>
        <h2>{title}</h2>
        {onRetryStatus ? (
          <p className="purchase-status-card__line" role="status">{statusLine}</p>
        ) : (
          <>
            {!activityTimeline ? <p className="purchase-status-card__line">{status.phase}</p> : null}
            {!activityTimeline && status.details.length ? <div className="purchase-status-card__details">{status.details.map((line, index) => <p key={`${index}-${line}`}>{line}</p>)}</div> : null}
            {showTimers ? <p className="purchase-status-card__timers">phase {formatElapsed(phaseSeconds)} | total {formatElapsed(totalSeconds)}</p> : null}
            <div className={`purchase-status-card__progress${percent == null ? "" : " purchase-status-card__progress--determinate"}`}>
              <span style={percent == null ? undefined : { width: `${percent}%` }} />
            </div>
            {activityTimeline ? <WorkflowActivity progress={progress} messages={logLines} statusLine={statusLine} isStopping={isStopping} /> : activityLines.length ? (
              <details className="purchase-status-activity">
                <summary>Activity ({activityLines.length} messages)</summary>
                <div className="purchase-status-activity__lines" role="log" aria-live="polite" aria-relevant="additions text">
                  {activityLines.map((line, index) => <p key={`${index}-${line}`}>{line}</p>)}
                </div>
              </details>
            ) : null}
          </>
        )}
        {onStop || onRetryStatus ? (
          <div className="purchase-status-actions purchase-status-actions--running">
            {onStop ? <button type="button" className="purchase-button purchase-button--stop-ghost" disabled={isStopping || stopDisabled} onClick={() => void handleStop()}>
              {isStopping ? "Stopping..." : "Stop"}
            </button> : null}
            {onRetryStatus ? <button type="button" className="purchase-button purchase-button--primary" disabled={isStopping} onClick={onRetryStatus}>Retry status</button> : null}
          </div>
        ) : null}
      </section>
    </div>
  );
}

export function PurchaseRecoRunningModal(props: PurchaseRecoRunningModalProps) {
  return <WorkflowRunningModal {...props} />;
}

export function WorkflowResultModal({ title, titleAside, onClose, children, actions }: WorkflowResultModalProps) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });

  return createPortal(
    <div className="purchase-status-backdrop purchase-result-backdrop">
      <section ref={modalRef} className="purchase-status-card purchase-status-card--success" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}>
        <h2>{title}{titleAside}</h2>
        <div className="purchase-status-card__result-body" role="region" aria-label="Result details" tabIndex={0}>{children}</div>
        <div className="purchase-status-actions">{actions}</div>
      </section>
    </div>,
    document.body,
  );
}

export function RecoResultNote({ message, logLines = EMPTY_LOG_LINES }: { message: string; logLines?: string[] }) {
  return (
    <div className="purchase-inline-note reco-result-note">
      <span>{message}</span>
      <RecoResultLogs logLines={logLines} />
    </div>
  );
}

function RecoResultLogs({ logLines }: { logLines: string[] }) {
  const [showLogs, setShowLogs] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");
  const logRef = useRef<HTMLTextAreaElement>(null);
  const logId = useId();
  const logText = logLines.join("\n\n");

  async function copyLogs() {
    try {
      await navigator.clipboard.writeText(logText);
      setCopyStatus("Copied");
    } catch {
      logRef.current?.focus();
      logRef.current?.select();
      setCopyStatus("Press Ctrl+C to copy the selected logs.");
    }
  }

  function closeLogs() {
    setShowLogs(false);
    setCopyStatus("");
  }

  if (!logLines.length) return null;
  return (
    <>
      <button type="button" className="purchase-button purchase-button--ghost reco-result-logs-button" aria-label="View logs" aria-haspopup="dialog" title="View logs" onClick={() => setShowLogs(true)}>
        <FileText size={18} aria-hidden="true" />
      </button>
      {showLogs ? (
        <WorkflowResultModal title="Reconciliation logs" onClose={closeLogs} actions={(
          <>
            <span className="reco-result-logs__feedback" role="status">{copyStatus}</span>
            <button type="button" className="purchase-button purchase-button--ghost" onClick={() => void copyLogs()}>Copy logs</button>
            <button type="button" className="purchase-button purchase-button--ghost" onClick={closeLogs}>Close</button>
          </>
        )}>
          <p className="purchase-status-card__line">Completed</p>
          <label className="reco-result-logs__label" htmlFor={logId}>Activity ({logLines.length} {logLines.length === 1 ? "message" : "messages"})</label>
          <textarea id={logId} className="reco-result-logs__text u-allow-select" ref={logRef} readOnly value={logText} />
        </WorkflowResultModal>
      ) : null}
    </>
  );
}

export function PurchaseRecoSuccessModal({ config, result, logLines = EMPTY_LOG_LINES, onClose, onOpenFile, onOpenFolder, onSaveWorkbook, savedPath, onShare }: PurchaseRecoSuccessModalProps) {
  const [saveError, setSaveError] = useState("");
  const [saving, setSaving] = useState(false);
  const saveWorkbook = async () => {
    setSaveError("");
    setSaving(true);
    try { await onSaveWorkbook?.(); }
    catch (error) { setSaveError(error instanceof Error ? error.message : String(error)); }
    finally { setSaving(false); }
  };
  const openSaved = async (action: () => Promise<void>) => {
    setSaveError("");
    try { await action(); } catch (error) { setSaveError(error instanceof Error ? error.message : String(error)); }
  };
  const summary = result.data?.summary ?? {};
  const diagnostics = result.data?.recoKind === "purchase_vs_2b" && Array.isArray(result.data.reviewState.source_diagnostics)
    ? result.data.reviewState.source_diagnostics as { period?: string; message?: string }[] : [];
  const warningText = [...new Set(diagnostics.filter(item => typeof item?.message === "string" && item.message.trim())
    .map(item => `${item.period ? `${formatGstPeriodSegments([item.period])}: ` : ""}${item.message}`))].join("\n");
  const matchItems = [
    { label: "Exact", value: summary.Exact },
    { label: "Strong", value: summary.Strong },
    { label: "Probable", value: summary.Probable },
    { label: "Total", value: summary.matched_rows },
  ];
  const mismatchItems = [
    { label: "Mismatch", value: summary.Mismatch },
    { label: config.booksOnlySummaryLabel, value: summary["in books, not in GSTR1"] ?? summary["in books, not in 2B"] },
    { label: config.portalOnlySummaryLabel, value: summary["in GSTR1, not in books"] ?? summary["in 2B, not in books"] },
  ];

  return (
    <WorkflowResultModal
      title={config.successTitle}
      titleAside={warningText ? <span className="purchase-status-warning" tabIndex={0} title={warningText} aria-label={`Warnings: ${warningText}`}><AlertTriangle aria-hidden="true" /><span>({diagnostics.length} {diagnostics.length === 1 ? "warning" : "warnings"})</span></span> : null}
      onClose={onClose}
      actions={(
        <>
          <RecoResultLogs logLines={logLines} />
          <button type="button" className="purchase-button purchase-button--ghost" onClick={onClose}>
            Close
          </button>
          {onShare ? <button type="button" className="purchase-button purchase-button--ghost" onClick={onShare}>Share</button> : null}
          {onSaveWorkbook ? <button type="button" className="purchase-button purchase-button--primary" disabled={saving} onClick={() => void saveWorkbook()}>
            Save workbook
          </button> : onOpenFile ? <button type="button" className="purchase-button purchase-button--primary" onClick={() => void openSaved(onOpenFile)}>
            {isRemoteBrowser() ? "Download" : "Open File"}
          </button> : null}
          {!isRemoteBrowser() && onOpenFolder ? <button type="button" className="purchase-button purchase-button--primary" onClick={() => void openSaved(onOpenFolder)}>
            Open Folder
          </button> : null}
        </>
      )}
    >
        {saveError ? <p className="purchase-inline-error" role="alert">{saveError}</p> : null}
        {savedPath ? <p className="purchase-status-card__path u-allow-select">Workbook saved: {savedPath}</p> : null}
        {result.data?.outputPath ? <p className="purchase-status-card__path u-allow-select">{isRemoteBrowser() ? remoteOutputName(result.data.outputPath) : result.data.outputPath}</p> : null}
        <Annual8aItcComparison details={result.data?.details} />
        {Object.keys(summary).length > 0 ? (
          <div className="purchase-status-summary">
            <section className="purchase-status-summary__group">
              <h3>Matches made</h3>
              <div className="purchase-status-summary__list">
                {matchItems.map((item) => (
                  <div key={item.label} className="purchase-status-summary__row">
                    <span>{item.label}</span>
                    <strong className="u-tabular-nums">{String(item.value ?? 0)}</strong>
                  </div>
                ))}
              </div>
            </section>
            <section className="purchase-status-summary__group">
              <h3>Mismatch</h3>
              <div className="purchase-status-summary__list">
                {mismatchItems.map((item) => (
                  <div key={item.label} className="purchase-status-summary__row">
                    <span>{item.label}</span>
                    <strong className="u-tabular-nums">{String(item.value ?? 0)}</strong>
                  </div>
                ))}
              </div>
            </section>
          </div>
        ) : null}
    </WorkflowResultModal>
  );
}
