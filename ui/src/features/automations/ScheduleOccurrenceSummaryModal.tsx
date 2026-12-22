import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Eye, FolderOpen, LoaderCircle, Play, RotateCcw, X } from "lucide-react";
import { ScheduleClientResults } from "./ScheduleClientResults";
import { ScheduleSummaryStatus as StatusLabel } from "./ScheduleSummaryStatus";
import { subscribeRuntimeChanges } from "../../api/runtimeChangeStream";
import { useAppStatus } from "../../app/status/AppStatusContext";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { getFileAccessAction } from "../../shared/fileAccessGesture";
import {
  fetchScheduleOccurrenceSummary,
  openScheduleOccurrenceArtifact,
  revealScheduleOccurrenceArtifact,
  type ScheduleOccurrenceSummary,
  type ScheduleOccurrenceSummaryRow,
  type ScheduleRecord,
  type ScheduleSummaryDestination,
} from "./api";

type Props = {
  schedule: Pick<ScheduleRecord, "schedule_id" | "name">;
  occurrenceId: string;
  schedulingAvailable?: boolean;
  onClose: () => void;
  onRunNow?: () => Promise<void> | void;
  onRetry?: () => Promise<void> | void;
};

const DESTINATION_ROUTES: Record<ScheduleSummaryDestination, string> = {
  downloads: "/downloads",
  notices: "/notices",
  appeals: "/appeals",
  drc03: "/drc03",
};

export function ScheduleOccurrenceSummaryModal({ schedule, occurrenceId, schedulingAvailable = true, onClose, onRunNow, onRetry }: Props) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  const { pushNotification } = useAppStatus();
  const [summary, setSummary] = useState<ScheduleOccurrenceSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionBusy, setActionBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setSummary(await fetchScheduleOccurrenceSummary(schedule.schedule_id, occurrenceId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Run details could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [occurrenceId, schedule.schedule_id]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (summary?.status !== "running") return;
    return subscribeRuntimeChanges(() => void load());
  }, [load, summary?.status]);

  const handleAction = async (action: "retry" | "runNow") => {
    const callback = action === "retry" ? onRetry : onRunNow;
    if (!callback) return;
    setActionBusy(true);
    setActionError("");
    try {
      await callback();
      if (action === "retry") await load();
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : "The schedule action could not be completed.");
    } finally {
      setActionBusy(false);
    }
  };

  const openDestination = (destination: ScheduleSummaryDestination) => {
    onClose();
    window.location.hash = DESTINATION_ROUTES[destination];
  };

  const handleArtifactAction = async (artifactId: string, action: "open" | "reveal") => {
    try {
      if (action === "open") {
        await openScheduleOccurrenceArtifact(schedule.schedule_id, occurrenceId, artifactId);
      } else {
        await revealScheduleOccurrenceArtifact(schedule.schedule_id, occurrenceId, artifactId);
      }
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "The downloaded file could not be opened.";
      pushNotification(message, { severity: "error" });
    }
  };

  const title = summary?.scheduleName || schedule.name;
  const status = summary?.status ?? "running";
  const firedAt = summary?.firedAt ? formatFireTime(summary.firedAt) : "Loading run details…";

  const dialog = <div className="schedule-modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
    <section ref={modalRef} className={`schedule-modal schedule-occurrence-summary${summary?.clients?.length ? " schedule-client-summary" : ""}`} role="dialog" aria-modal="true" aria-labelledby="schedule-occurrence-summary-title" tabIndex={-1}>
      <header>
        <div>
          <h2 id="schedule-occurrence-summary-title">{title}</h2>
          <p className="schedule-occurrence-summary__meta">{firedAt} · <StatusLabel status={status} /></p>
        </div>
        <button className="icon-button" type="button" aria-label="Close run summary" onClick={onClose}><X size={18} /></button>
      </header>
      <div className="schedule-modal__body schedule-occurrence-summary__body">
        {loading && !summary ? <div className="schedule-summary-state" role="status"><LoaderCircle className="schedule-loading-icon" size={24} /><span>Loading run details…</span></div> : null}
        {error ? <div className="schedule-error" role="alert"><span>{error}</span><button type="button" onClick={() => void load()}>Retry</button></div> : null}
        {summary ? <>
          {summary.message ? <p className="schedule-message" role="status">{summary.message}</p> : null}
          {summary.clients?.length ? <ScheduleClientResults key={occurrenceId} clients={summary.clients} progress={summary.clientProgress} onArtifactAction={handleArtifactAction} onOpenDestination={openDestination} /> : <>
            <SummaryTable rows={summary.rows} onOpenDestination={openDestination} onArtifactAction={handleArtifactAction} />
            {summary.progress ? <p className="schedule-occurrence-summary__progress" role="status">Progress · {summary.progress.completed} / {summary.progress.total} completed</p> : null}
          </>}
        </> : null}
        {actionError ? <p className="schedule-error" role="alert">{actionError}</p> : null}
      </div>
      <footer>
        <button type="button" onClick={onClose}>Close</button>
        {(summary?.status === "failed" || summary?.status === "partial") && summary.rows.some((row) => row.canRetry) && onRetry ? <button type="button" disabled={actionBusy || !schedulingAvailable} onClick={() => void handleAction("retry")}><RotateCcw size={15} /> {actionBusy ? "Retrying…" : "Retry"}</button> : null}
        {summary?.status !== "running" && summary?.canRunNow && onRunNow ? <button className="schedules-primary" type="button" disabled={actionBusy || !schedulingAvailable} onClick={() => void handleAction("runNow")}><Play size={15} /> Run now</button> : null}
      </footer>
    </section>
  </div>;
  return createPortal(dialog, document.body);
}

function SummaryTable({ rows, onOpenDestination, onArtifactAction }: { rows: ScheduleOccurrenceSummaryRow[]; onOpenDestination: (destination: ScheduleSummaryDestination) => void; onArtifactAction: (artifactId: string, action: "open" | "reveal") => Promise<void> }) {
  if (!rows.length) return <div className="schedule-summary-state"><span>No run details are available.</span></div>;
  return <div className="schedule-occurrence-summary__table-wrap"><table className="schedule-occurrence-summary__table"><thead><tr><th scope="col">Action</th><th scope="col">Client / segments</th><th scope="col">Period</th><th scope="col">Status</th><th scope="col"><span className="visually-hidden">Open</span></th></tr></thead><tbody>{rows.map((row) => {
    const artifactIds = row.directArtifactIds?.length ? row.directArtifactIds : row.directArtifactId ? [row.directArtifactId] : [];
    const runArtifactAction = (action: "open" | "reveal") => void Promise.all(artifactIds.map((artifactId) => onArtifactAction(artifactId, action)));
    const handleDirectArtifactClick = (event: React.MouseEvent<HTMLButtonElement>) => {
      runArtifactAction(getFileAccessAction(event) ?? "open");
    };
    return <tr key={row.actionKey}><td>{row.actionLabel}</td><td>{compactLabels(row.targetLabels, row.targetOverflowCount)}</td><td>{compactLabels(row.periodLabels, row.periodOverflowCount)}</td><td><StatusLabel status={row.status} /></td><td>{artifactIds.length ? <span className="schedule-summary-file-actions"><button className="schedule-summary-view" type="button" onClick={handleDirectArtifactClick}>{artifactIds.length === 1 ? "Open file" : "Open files"}</button><button className="schedule-summary-folder" type="button" aria-label={artifactIds.length === 1 ? "Open containing folder" : "Open containing folders"} title={artifactIds.length === 1 ? "Open containing folder" : "Open containing folders"} onClick={() => runArtifactAction("reveal")}><FolderOpen size={17} />{artifactIds.length > 1 ? " Reveal folders" : null}</button></span> : null}{row.destination ? <button className="schedule-summary-view" type="button" onClick={() => onOpenDestination(row.destination!)}><Eye size={15} /> View</button> : null}</td></tr>;
  })}</tbody></table></div>;
}

function compactLabels(labels: string[], overflowCount: number): string {
  const visible = labels.slice(0, 3);
  const remainder = Math.max(0, overflowCount) + Math.max(0, labels.length - visible.length);
  return [...visible, remainder ? `+${remainder}` : ""].filter(Boolean).join(", ") || "—";
}

function formatFireTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Run time unavailable";
  return date.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "2-digit", year: "numeric", hour: "numeric", minute: "2-digit", hour12: true });
}
