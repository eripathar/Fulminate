import { CheckCircle2, CircleAlert, Clock3, FileCheck2, LoaderCircle } from "lucide-react";
import type { ScheduleClientActionStatus } from "./api";

const LABELS: Record<ScheduleClientActionStatus, string> = {
  running: "Running", pending: "Waiting", completed: "Completed", already_available: "Already available",
  partial: "Partial", failed: "Failed", unavailable: "Unavailable", cancelled: "Cancelled",
  action_required: "Needs attention", unknown: "Not reported yet",
};

export function ScheduleSummaryStatus({ status }: { status: ScheduleClientActionStatus }) {
  const Icon = status === "running" ? LoaderCircle : status === "completed" ? CheckCircle2
    : status === "already_available" ? FileCheck2 : status === "pending" || status === "unknown" ? Clock3 : CircleAlert;
  return <span className={`schedule-summary-status schedule-summary-status--${status}`}><Icon size={16} className={status === "running" ? "schedule-loading-icon" : undefined} /> {LABELS[status]}</span>;
}
