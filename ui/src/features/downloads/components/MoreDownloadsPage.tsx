import { useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { requestBlob, requestJson } from "../../../api/client";
import type { AppStatusCategory } from "../../../app/status/AppStatusContext";
import type { SelectedClient, PortalStatus } from "../../clients/records";
import { buildSelectionItems, splitSelectionConflicts } from "../downloadSelection";
import { mapDownloadsMatrix } from "../api";
import type { DownloadConflictAction, DownloadSelectionItem, DownloadsMatrix } from "../records";
import { useDownloadsMatrixSelection } from "../useDownloadsMatrixSelection";
import { mayStartAnnualDownload } from "../moreDownloadsSequencing";
import { DownloadsActionBar } from "./DownloadsActionBar";
import { DownloadsConflictModal } from "./DownloadsConflictModal";
import { DownloadsMatrixTable } from "./DownloadsMatrixTable";
import { DownloadsStatusModal } from "./DownloadsStatusModal";

type MatrixApi = Parameters<typeof mapDownloadsMatrix>[0];
type MatrixJob = { job_id: string; status: string; message: string; pct?: number; completed_items?: string[]; items?: unknown[]; skipped?: number; errors?: string[] };

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

function toPayload(items: DownloadSelectionItem[]) {
  return items.map((item) => ({ period: item.period, column_key: item.columnKey }));
}

export function MoreDownloadsPage({
  selectedClient, ensurePortalReady, onStatusEvent, onNavigatePage,
}: {
  selectedClient: SelectedClient;
  ensurePortalReady: () => Promise<PortalStatus>;
  onStatusEvent?: (category: AppStatusCategory, message: string) => void;
  onNavigatePage: () => void;
}) {
  const client = useQueryClient();
  const queryKey = ["downloads", "matrix", 2, selectedClient.clientId] as const;
  const matrixQuery = useQuery({
    queryKey,
    queryFn: async () => mapDownloadsMatrix(await requestJson<MatrixApi>(`/api/appeals/matrix?client_id=${encodeURIComponent(selectedClient.clientId)}`)),
  });
  const matrix: DownloadsMatrix | undefined = matrixQuery.data;
  const selectionState = useDownloadsMatrixSelection(matrix);
  const selectionItems = useMemo(() => buildSelectionItems(matrix, selectionState.selection), [matrix, selectionState.selection]);
  const { existingItems, downloadableItems } = useMemo(() => splitSelectionConflicts(selectionItems), [selectionItems]);
  const [conflictsOpen, setConflictsOpen] = useState(false);
  const [job, setJob] = useState<MatrixJob | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [annualStage, setAnnualStage] = useState(false);
  const jobRef = useRef<string>("");
  const downloadButtonRef = useRef<HTMLButtonElement>(null);
  const isRunning = job?.status === "running" || job?.status === "started";
  const refresh = async () => client.invalidateQueries({ queryKey });

  const run = async (conflictAction: DownloadConflictAction) => {
    const portal = await ensurePortalReady();
    if (portal.state !== "logged_in" || !portal.sessionId) throw new Error(portal.message || "Portal login is required before starting checks.");
    const monthlyItems = selectionItems.filter((item) => item.columnKey !== "table8a");
    const annualItems = selectionItems.filter((item) => item.columnKey === "table8a" && (conflictAction !== "skip" || !item.hasExistingResult));
    const errors: string[] = [];
    const completed: string[] = [];
    let stopped = false;
    jobRef.current = "";
    setJob({ job_id: "", status: "running", message: "Starting selected downloads." });
    try {
    if (monthlyItems.length) {
    const started = await requestJson<MatrixJob>("/api/appeals/matrix/sync", {
      method: "POST",
      body: JSON.stringify({ client_id: selectedClient.clientId, session_id: portal.sessionId, conflict_action: conflictAction, items: toPayload(monthlyItems) }),
    });
    jobRef.current = started.job_id;
    setJob({ ...started, status: "running", message: "Starting selected status checks." });
    for (;;) {
      await new Promise<void>((resolve) => window.setTimeout(resolve, 1200));
      const current = await requestJson<MatrixJob>(`/api/appeals/sync/${encodeURIComponent(jobRef.current)}`);
      setJob({ ...current, status: "running" });
      onStatusEvent?.("DOWNLOAD_PROGRESS", current.message);
      if (!["running", "started"].includes(current.status)) { if (current.status !== "done") { errors.push(...(current.errors?.length ? current.errors : [current.message])); stopped = !mayStartAnnualDownload(current.status); } else completed.push("Appeal and DRC-03 checks complete."); break; }
    }
    }
    if (annualItems.length && !stopped) {
      setAnnualStage(true);
      setJob({ job_id: "", status: "running", message: "Downloading Table 8A. This step cannot be stopped from this window." });
      const started = await requestJson<{job_id: string}>("/gstr9/start", { method: "POST", body: JSON.stringify({ client_id: selectedClient.clientId, session_id: portal.sessionId, artifacts: ["table8a"], conflict_action: conflictAction }) });
      for (;;) {
        await new Promise<void>((resolve) => window.setTimeout(resolve, 1200));
        const current = await requestJson<{status: string; message: string; errors: string[]; outcomes: Array<{key: string; status: string; message?: string}>}>(`/gstr9/status/${encodeURIComponent(started.job_id)}`);
        setJob({ job_id: started.job_id, status: "running", message: current.message, errors });
        if (current.status !== "running") {
          const outcome = current.outcomes?.find((item) => item.key === "table8a");
          if (current.status !== "done" || !outcome || !["ready", "skipped"].includes(outcome.status)) errors.push(...(current.errors?.length ? current.errors : [outcome?.message || current.message]));
          else completed.push(outcome.status === "skipped" ? "Existing Table 8A skipped." : "Table 8A download complete.");
          break;
        }
      }
    }
    } catch (error) { errors.push(error instanceof Error ? error.message : "Selected download could not complete."); }
    finally {
      setAnnualStage(false);
      setJob({ job_id: "", status: errors.length ? "error" : "done", message: completed.join(" ") || (errors.length ? "Selected operations could not complete." : "Existing files skipped."), errors });
      await refresh();
      selectionState.setSelection(new Set());
    }
  };

  const downloadSelected = () => {
    if (existingItems.length) { setConflictsOpen(true); return; }
    void run("skip").catch((error) => onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Could not start selected checks."));
  };
  const runConflictChoice = (choice: DownloadConflictAction) => {
    setConflictsOpen(false);
    void run(choice).catch((error) => onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Could not start selected downloads."));
  };
  const exportSelected = async () => {
    const monthlyItems = selectionItems.filter((item) => item.columnKey !== "table8a");
    if (!monthlyItems.length) throw new Error("Select Appeal or DRC-03 items to export.");
    const blob = await requestBlob("/api/appeals/matrix/export", { method: "POST", body: JSON.stringify({ client_id: selectedClient.clientId, items: toPayload(monthlyItems) }) });
    download(blob, "more-downloads.xlsx");
  };
  const openFolder = async () => requestJson("/api/appeals/matrix/open-folder", { method: "POST", body: JSON.stringify({ client_id: selectedClient.clientId }) });
  const cancel = async () => {
    if (!jobRef.current) return;
    setCancelling(true);
    try { await requestJson(`/api/appeals/sync/${encodeURIComponent(jobRef.current)}/end`, { method: "POST" }); }
    finally { setCancelling(false); }
  };

  if (matrixQuery.isLoading) return <div className="downloads-loading">Loading more downloads matrix...</div>;
  if (matrixQuery.error) return <div className="downloads-loading">More downloads coming soon.</div>;
  if (!matrix?.groups.length) return <div className="downloads-loading">More downloads coming soon.</div>;

  return <section className="downloads-page" data-testid="downloads-page-2"><div className="downloads-matrix-shell">
    <DownloadsMatrixTable
      matrix={matrix} selection={selectionState.selection} hoveredPeriod={selectionState.hoveredPeriod} hoveredColumn={selectionState.hoveredColumn}
      collapsedFys={selectionState.collapsedFys} isSelectable={selectionState.isSelectable}
      onToggleAllSelection={selectionState.toggleAllSelection} onToggleFyExpanded={selectionState.toggleFyExpanded}
      onToggleFySelection={selectionState.toggleFySelection} onToggleFyColumnSelection={selectionState.toggleFyColumnSelection}
      onToggleRowSelection={selectionState.toggleRowSelection} onToggleSelection={selectionState.toggleSelection}
      onAddSelection={(keys) => selectionState.setSelection((current) => new Set([...current, ...keys]))}
      onHoveredPeriodChange={selectionState.setHoveredPeriod} onHoveredColumnChange={selectionState.setHoveredColumn}
      gstinFolder={selectedClient.gstinFolder} page={2} onNavigatePage={onNavigatePage}
    />
    <DownloadsActionBar
      downloadButtonRef={downloadButtonRef}
      selectedCount={selectionItems.length} isBusy={isRunning} canOpenFolder validate={false} canValidate={false}
      onClear={() => selectionState.setSelection(new Set())}
      onDownload={downloadSelected}
      onExport={() => void exportSelected().catch((error) => onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Export failed."))}
      onOpenFolder={() => void openFolder().catch((error) => onStatusEvent?.("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open the data folder."))}
      onValidateChange={() => undefined}
    />
  </div>
  {conflictsOpen ? <DownloadsConflictModal existingItems={existingItems} directItemsCount={downloadableItems.length} onClose={() => setConflictsOpen(false)} onSkipExisting={() => runConflictChoice("skip")} onOverwriteExisting={() => runConflictChoice("overwrite")} /> : null}
  {job ? <DownloadsStatusModal downloadButtonRef={downloadButtonRef} title="Selected downloads" message={job.message} isRunning={isRunning} isCancelling={cancelling} canCancel={!annualStage} completedBatches={job.completed_items?.length ?? 0} totalBatches={(job.items?.length ?? selectionItems.length)} filesDownloaded={0} stats={{ downloaded: job.completed_items?.length ?? 0, skippedExisting: job.skipped ?? 0, overwritten: 0, failed: job.status === "error" ? 1 : 0 }} errors={job.errors ?? (job.status === "error" ? [job.message] : [])} itemResults={{}} onClose={() => !isRunning && setJob(null)} onCancel={() => void cancel()} /> : null}
  </section>;
}
