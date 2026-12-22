import { useEffect, useMemo, useState } from "react";
import { Check } from "lucide-react";
import {
  type IncomeTaxBasicDataJobResult,
  startIncomeTaxBasicDataJob,
  type IncomeTaxBasicDataItem,
} from "../../clients/incomeTaxApi";
import { PortalWorkflowModal } from "../../clients/components/PortalWorkflowModal";
import { openActivity } from "../../../app/activity/activityApi";
import { fetchActivity } from "../../../app/activity/activityApi";

type BasicDumpKey = "26as" | "ais_tis" | "prefill";

type IncomeTaxRunCardProps = {
  loginId: string;
  assessmentYear: string;
  postStatus: (category: "LOGIN_STATUS" | "GENERAL_ERROR", message: string) => void;
  onEnsureLogin: () => Promise<string>;
};

const basicDumpRows: Array<{ key: BasicDumpKey; label: string }> = [
  { key: "26as", label: "26AS" },
  { key: "ais_tis", label: "AIS & TIS" },
  { key: "prefill", label: "Pre fill JSON" },
];

export function IncomeTaxRunCard({ loginId, assessmentYear, postStatus, onEnsureLogin }: IncomeTaxRunCardProps) {
  const [selected, setSelected] = useState<Record<BasicDumpKey, boolean>>({
    "26as": true,
    ais_tis: true,
    prefill: true,
  });
  const [isRunning, setIsRunning] = useState(false);
  const [completedJob, setCompletedJob] = useState<IncomeTaxBasicDataJobResult | null>(null);
  const [completionState, setCompletionState] = useState<{
    status: "succeeded" | "failed" | "action_required";
    title: string;
    message: string;
    details: string[];
  } | null>(null);
  const [canOpenFolder, setCanOpenFolder] = useState(false);
  const [statusModalItems, setStatusModalItems] = useState<IncomeTaxBasicDataItem[]>([]);

  const items = useMemo<IncomeTaxBasicDataItem[]>(() => {
    const nextItems: IncomeTaxBasicDataItem[] = [];
    if (selected["26as"]) {
      nextItems.push("26as");
    }
    if (selected.ais_tis) {
      nextItems.push("ais_tis");
    }
    if (selected.prefill) {
      nextItems.push("prefill");
    }
    return Array.from(new Set(nextItems));
  }, [selected]);

  const canRun = items.length > 0 && !isRunning;
  const completionStatusLabel =
    completionState?.status === "action_required"
      ? "Download incomplete"
      : completionState?.status === "failed"
        ? "Download failed"
        : "Download complete";

  useEffect(() => {
    if (!completedJob?.activityId) {
      return;
    }
    let cancelled = false;
    const poll = async () => {
      try {
        const snapshot = await fetchActivity("");
        const activity = snapshot.activities.find((item) => item.activity_id === completedJob.activityId);
        if (cancelled || !activity) {
          return;
        }
        setCanOpenFolder(Boolean(activity.can_open_folder));
        if (activity.status === "succeeded" || activity.status === "failed" || activity.status === "action_required") {
          const failed = activity.status === "failed" || activity.status === "action_required";
          setCompletionState({
            status: activity.status,
            title: `AY ${assessmentYear} basics download`,
            message: failed ? (activity.latest_message || "Income Tax Basic Dump failed.") : "",
            details: statusModalItems.length ? statusModalItems.map((item) => (item === "26as" ? "26AS" : item === "ais_tis" ? "AIS & TIS" : "Pre fill JSON")) : [],
          });
        }
      } catch {
        // Keep waiting while the activity snapshot catches up.
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 1200);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [completedJob?.activityId]);

  async function runBasicDump(runItems = items) {
    if (!runItems.length) {
      postStatus("GENERAL_ERROR", "Select at least one Basic Dump item.");
      return;
    }

    setIsRunning(true);
    setCompletedJob(null);
    setCompletionState(null);
    setCanOpenFolder(false);
    try {
      const activeLoginId = loginId.trim() || await onEnsureLogin();
      if (!activeLoginId.trim()) {
        postStatus("GENERAL_ERROR", "Income Tax login is required before running Basic Dump.");
        return;
      }
      const nextResult = await startIncomeTaxBasicDataJob(activeLoginId, assessmentYear, runItems);
      postStatus(nextResult.state === "error" ? "GENERAL_ERROR" : "LOGIN_STATUS", nextResult.message);
      window.dispatchEvent(new Event("fulminate:activity-queue"));
      setStatusModalItems(runItems);
      setCompletedJob(nextResult);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Income Tax Basic Dump failed.";
      postStatus("GENERAL_ERROR", message);
    } finally {
      setIsRunning(false);
    }
  }

  return (
    <section className="glass-panel ui-panel dashboard-panel dashboard-panel--compact income-tax-portal-panel">
      <div className="glass-panel__shine" />
      <div className="dashboard-panel__header ui-section-header">
        <h2 className="dashboard-panel__title">
          <span>AY {assessmentYear} Basics</span>
        </h2>
      </div>

      <div className="dashboard-launcher-list income-tax-basic-dump-list">
        {basicDumpRows.map((row) => (
          <button
            key={row.key}
            className="dashboard-launcher-card income-tax-check-row"
            type="button"
            aria-pressed={selected[row.key]}
            onClick={() => setSelected((current) => ({ ...current, [row.key]: !current[row.key] }))}
          >
            <span className="income-tax-check-row__box">
              {selected[row.key] ? <Check aria-hidden="true" /> : null}
            </span>
            <span className="income-tax-check-row__label">{row.label}</span>
          </button>
        ))}
        <button
          className="downloads-primary-button income-tax-run-action"
          type="button"
          onClick={() => void runBasicDump()}
          disabled={!canRun}
          title="Run Basic Dump"
          aria-label="Run Income Tax Basic Dump"
        >
          <span>Download</span>
        </button>
      </div>

      {completedJob && completionState ? (
        <PortalWorkflowModal
          mode="income_tax_complete"
          portalLabel="Income Tax Portal"
          title={completionState.title}
          message={completionState.message}
          detail={completionState.status === "succeeded" ? "Downloaded items:" : "Failed items:"}
          details={completionState.details}
          statusLabel={completionStatusLabel}
          isBusy={isRunning}
          onClose={() => {
            setCompletionState(null);
            setCompletedJob(null);
          }}
          onOpenFolder={canOpenFolder ? () => void openActivity(completedJob.activityId, "folder") : undefined}
        />
      ) : null}
    </section>
  );
}
