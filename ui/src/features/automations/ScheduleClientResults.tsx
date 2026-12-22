import { useId, useState } from "react";
import { ChevronDown, CircleAlert, FileCheck2, FolderOpen } from "lucide-react";
import { getFileAccessAction } from "../../shared/fileAccessGesture";
import type { ScheduleClientAction, ScheduleClientProgress, ScheduleClientSummary, ScheduleSummaryDestination } from "./api";
import { ScheduleSummaryStatus } from "./ScheduleSummaryStatus";
import "../../styles/schedule-client-results.css";

type Props = {
  clients: ScheduleClientSummary[];
  progress?: ScheduleClientProgress;
  onArtifactAction: (artifactId: string, action: "open" | "reveal") => Promise<void>;
  onOpenDestination: (destination: ScheduleSummaryDestination) => void;
};

const COUNT_LABELS = {
  completed: "completed", already_available: "already available", partial: "partial", failed: "failed",
  unavailable: "unavailable", cancelled: "cancelled", action_required: "need attention",
  running: "running", pending: "waiting", unknown: "not reported yet",
} as const;
const ISSUE_STATUSES = new Set(["failed", "partial", "unavailable", "cancelled", "action_required"]);

function countLabel(client: ScheduleClientSummary) {
  return (Object.keys(COUNT_LABELS) as (keyof typeof COUNT_LABELS)[])
    .filter((status) => (client.counts[status] ?? 0) > 0)
    .map((status) => `${client.counts[status]} ${COUNT_LABELS[status]}`).join(" · ") || "No action results available";
}

function periods(row: ScheduleClientAction) {
  return [...row.periodLabels, row.periodOverflowCount ? `+${row.periodOverflowCount}` : ""].filter(Boolean).join(", ") || "—";
}

export function ScheduleClientResults({ clients, progress, onArtifactAction, onOpenDestination }: Props) {
  const prefix = useId();
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [issuesOnly, setIssuesOnly] = useState(false);
  const [search, setSearch] = useState("");
  const shown = clients.filter((client) => client.clientName.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  const allCollapsed = shown.length > 0 && shown.every((client) => collapsed.has(client.clientId));
  const toggle = (clientId: string) => setCollapsed((current) => {
    const next = new Set(current);
    if (next.has(clientId)) next.delete(clientId); else next.add(clientId);
    return next;
  });
  const toggleAll = () => setCollapsed((current) => {
    const next = new Set(current);
    for (const client of shown) { if (allCollapsed) next.delete(client.clientId); else next.add(client.clientId); }
    return next;
  });

  return <div className="client-run-results">
    {progress ? <div className="client-run-overview" role="status"><strong>{progress.finished} of {progress.total} {progress.total === 1 ? "client" : "clients"} finished</strong><span>{progress.successful} fully successful · {progress.withIssues} with issues</span></div> : null}
    <div className="client-run-toolbar">
      <label className="client-run-search"><span className="visually-hidden">Find client</span><input type="search" value={search} placeholder="Find client" onChange={(event) => setSearch(event.target.value)} /></label>
      <label className="client-run-issues"><input type="checkbox" checked={issuesOnly} onChange={(event) => setIssuesOnly(event.target.checked)} />Actions with issues</label>
      <button className="client-run-text-button" type="button" disabled={!shown.length} onClick={toggleAll}>{allCollapsed ? "Expand all" : "Collapse all"}</button>
    </div>
    <div className="client-run-sections">
      {!shown.length ? <p className="client-run-empty">No clients match “{search}”.</p> : shown.map((client, index) => {
        const rows = issuesOnly ? client.rows.filter((row) => ISSUE_STATUSES.has(row.status)) : client.rows;
        const open = !collapsed.has(client.clientId);
        const id = `${prefix}-client-${index}`;
        return <section className="client-run-section" key={client.clientId} aria-labelledby={`${id}-title`}>
          <button className="client-run-section-toggle" type="button" aria-expanded={open} aria-controls={`${id}-results`} onClick={() => toggle(client.clientId)}>
            <ChevronDown size={18} className={open ? "client-run-chevron" : "client-run-chevron client-run-chevron--closed"} />
            <span className="client-run-identity"><span className="client-run-client-name" id={`${id}-title`}>{client.clientName}</span><span className="client-run-counts">{countLabel(client)}</span></span>
            <ScheduleSummaryStatus status={client.status} />
          </button>
          <div id={`${id}-results`} hidden={!open}>
            {rows.length ? <div className="client-run-table-wrap"><table className="schedule-occurrence-summary__table client-run-table">
              <caption className="visually-hidden">Results for {client.clientName}</caption>
              <thead><tr><th scope="col">Action</th><th scope="col">Period</th><th scope="col">Status</th><th scope="col">Files</th></tr></thead>
              <tbody>{rows.map((row) => {
                const ids = row.directArtifactIds?.length ? row.directArtifactIds : row.directArtifactId ? [row.directArtifactId] : [];
                const access = (action: "open" | "reveal") => void Promise.all(ids.map((id) => onArtifactAction(id, action)));
                return <tr key={row.actionKey}>
                  <th scope="row"><span>{row.actionLabel}</span>{row.message ? <span className={`client-run-message${ISSUE_STATUSES.has(row.status) ? " client-run-message--failed" : ""}`}>{ISSUE_STATUSES.has(row.status) ? <CircleAlert size={14} /> : null}{row.message}</span> : null}</th>
                  <td>{periods(row)}</td><td><ScheduleSummaryStatus status={row.status} /></td>
                  <td>{ids.length ? <div className="client-run-file-actions"><button className="client-run-open" type="button" onClick={(event) => access(getFileAccessAction(event) ?? "open")}>{ids.length === 1 ? "Open file" : "Open files"}</button><button className="client-run-icon client-run-folder" type="button" aria-label={`Reveal ${row.actionLabel} ${ids.length === 1 ? "folder" : "folders"} for ${client.clientName}`} onClick={() => access("reveal")}><FolderOpen size={18} /></button></div> : row.destination ? <button className="client-run-open" type="button" onClick={() => onOpenDestination(row.destination!)}>View results</button> : <span className="client-run-no-file" aria-label="No file">—</span>}</td>
                </tr>;
              })}</tbody>
            </table></div> : <div className="client-run-empty"><FileCheck2 size={18} /><span>{issuesOnly ? "No issues for this client." : "No action results are available for this client."}</span></div>}
          </div>
        </section>;
      })}
    </div>
  </div>;
}
