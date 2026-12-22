import { useEffect, useId, useMemo, useRef, useState } from "react";
import { CheckCircle2, ChevronDown, Circle, CircleAlert, CircleDot, CirclePause, LoaderCircle, TriangleAlert } from "lucide-react";
import { activityNumber, activityView, visibleActivityRows, type ActivityState, type WorkflowProgress } from "../workflowProgress";
import "../../styles/workflow-activity.css";

const STATE_LABELS: Record<ActivityState, string> = {
  upcoming: "Upcoming", running: "Running", waiting: "Awaiting user action", completed: "Completed",
  issues: "Needs attention", failed: "Failed", skipped: "Skipped", stopping: "Stopping", stopped: "Stopped",
};

export function WorkflowActivity({ progress, messages, statusLine, isStopping = false, timeline = false, durations }: {
  progress?: WorkflowProgress | null; messages: readonly string[]; statusLine: string; isStopping?: boolean;
  timeline?: boolean;
  durations?: Readonly<Record<string, string>>;
}) {
  const [expanded, setExpanded] = useState(false);
  const [showDetails, setShowDetails] = useState(false);
  const listId = useId();
  const logRef = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);
  const view = useMemo(() => activityView(progress, messages, statusLine), [progress, messages, statusLine]);
  const rows = visibleActivityRows(view, expanded || timeline);
  const lastMessages = view.rows[view.rows.length - 1]?.rawMessages;
  const lastMessage = lastMessages?.[lastMessages.length - 1];
  const hasDetails = expanded && rows.some(row => row.matching || row.periods || row.summary || row.compactDetail);
  useEffect(() => {
    if (expanded && followLatest.current && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [expanded, view.rows.length, lastMessage]);
  return <div className={timeline ? "workflow-activity workflow-activity--timeline" : "workflow-activity"}>
    {timeline ? <h2 className="workflow-activity__heading">Activity</h2> : <div className="workflow-activity__toolbar">
      <button type="button" className="workflow-activity__toggle" aria-expanded={expanded} aria-controls={listId} onClick={() => setExpanded(value => !value)}>
        <span>{view.monthProgress && view.monthProgress.total > 0 ? `Activity · ${view.monthProgress.checked}/${view.monthProgress.total} months checked` : `Activity (${view.rows.length} activities)`}</span><ChevronDown aria-hidden="true" />
      </button>
      {hasDetails && <button type="button" className="workflow-activity__details-toggle" aria-pressed={showDetails} aria-controls={listId} onClick={() => setShowDetails(value => !value)}>
        Show details
      </button>}
    </div>}
    {view.needsAttention ? <p className="workflow-activity__attention" role="status"><TriangleAlert aria-hidden="true" />Output needs attention</p> : null}
    <div id={listId} ref={logRef} className={`workflow-activity__list${expanded ? " workflow-activity__list--expanded" : ""}`} role={timeline ? "list" : "log"} aria-label="Workflow activities" aria-live={timeline ? undefined : "polite"} aria-relevant={timeline ? undefined : "additions text"} tabIndex={expanded ? 0 : undefined} onScroll={() => {
      const element = logRef.current;
      if (element) followLatest.current = element.scrollHeight - element.scrollTop - element.clientHeight < 32;
    }}>
      {rows.map(row => {
        const state = isStopping && row.state === "running" ? "stopping" : row.state;
        const Icon = state === "completed" ? CheckCircle2 : state === "running" ? LoaderCircle
          : state === "failed" ? CircleAlert : state === "issues" ? TriangleAlert
          : state === "waiting" || state === "stopping" || state === "stopped" ? CirclePause
          : state === "upcoming" || state === "skipped" ? Circle : CircleDot;
        const showLabel = state && state !== "completed" && (!timeline || (state !== "upcoming" && state !== "running"));
        const iconLabel = state && !showLabel ? STATE_LABELS[state] : undefined;
        const detail = [showLabel && STATE_LABELS[state], durations?.[row.key] ?? row.compactDetail].filter(Boolean).join(" · ");
        const matching = state === "running" && row.matching && !row.matching.complete ? row.matching : undefined;
        const hasRawDetails = hasDetails && showDetails && (row.matching || row.periods || row.summary || row.compactDetail);
        return <div key={row.key} role={timeline ? "listitem" : undefined} className={`workflow-activity__row workflow-activity__row--${state ?? "neutral"}`}>
          <Icon aria-label={iconLabel} aria-hidden={iconLabel ? undefined : true} role={iconLabel ? "img" : undefined} />
          {matching || row.periods || row.summary || hasRawDetails ? <div className="workflow-activity__content">
            <div className="workflow-activity__row-heading">
              <span className={matching ? "workflow-activity__stage-title" : undefined}>{row.message}</span>
              {matching?.percent !== undefined && <strong className="workflow-activity__percent">{matching.percent}%</strong>}
              {row.periods && <span>{row.periods.summary}</span>}
            </div>
            {row.periods?.warning && <div className="workflow-activity__warning"><TriangleAlert aria-hidden="true" />{row.periods.warning}</div>}
            {row.summary && <div className="workflow-activity__summary">{row.summary}</div>}
            {matching && <div className="workflow-activity__matching">
              {matching.pairs && <div>{matching.pairs.map(pair => activityNumber.format(pair)).join(" / ")} {matching.pairLabel ?? "candidate pairs"}</div>}
              {matching.percent !== undefined && <progress className="workflow-activity__pair-progress" max={matching.pairs?.[1]} value={matching.pairs?.[0]} aria-label={matching.minimal ? "Rows processed" : "Candidate pairs processed"} />}
              <dl className="workflow-activity__metrics">
                {matching.metrics.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? "—"}</dd></div>)}
              </dl>
              {matching.eta && <div>Estimated remaining {matching.eta}</div>}
            </div>}
            {hasRawDetails && <div className="workflow-activity__raw" aria-live="off">{row.rawMessages.join("\n\n")}</div>}
          </div> : <span>{row.message}</span>}
          {detail && <span className="workflow-activity__state">{detail}</span>}
        </div>;
      })}
    </div>
  </div>;
}
