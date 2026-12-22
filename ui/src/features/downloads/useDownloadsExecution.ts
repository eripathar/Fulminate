import { useSyncExternalStore } from "react";
import { activeDownloadConflict, answerGstr3bFilingPrompt, getDownloadsJob, startDownloadsJob, stopDownloadsJob } from "./api";
import type { ActiveDownloadConflict } from "./api";
import { filterSelectionItemsForBatch } from "./downloadSelection";
import type { DownloadConflictAction, DownloadJobBatch, DownloadJobStatus, DownloadSelectionItem } from "./records";
import type { AppStatusCategory } from "../../app/status/AppStatusContext";
import { useAppStatus } from "../../app/status/AppStatusContext";
import { draftDiscardMessages, notifyDiscardedGstr3bDrafts } from "./draftDiscardNotifications";
import type { DownloadsExecutionState } from "./downloadsExecutionState";

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

const RESOURCE_RELEASE_TIMEOUT_MS = 12_000;

const RETURN_LABELS: Record<string, string> = {
  GSTR1_zip: "GSTR 1",
  GSTR1_pdf: "GSTR 1",
  GSTR1_json: "GSTR 1",
  GSTR2B_json: "GSTR 2B",
  GSTR3B_pdf: "GSTR 3B",
  GSTR3B_json: "GSTR 3B",
};

function activeDownloadLabel(conflict: ActiveDownloadConflict): string {
  const labels = [...new Set(conflict.returnKeys.map((key) => RETURN_LABELS[key] ?? "Selected return"))];
  return labels.join(", ") || "Selected return";
}

function activePeriodsLabel(periods: string[]): string {
  return periods.map((period) => {
    const match = /^(0[1-9]|1[0-2])(\d{4})$/.exec(period);
    if (!match) return period;
    return new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" }).format(
      new Date(Number(match[2]), Number(match[1]) - 1, 1),
    );
  }).join(", ");
}

function isPendingBrowserGstr1(item: DownloadJobStatus["itemResults"][string] | undefined): boolean {
  return item?.status === "pending" && item.columnKey === "GSTR1_zip" && item.source === "browser_fallback";
}

export function useDownloadsExecution(state: DownloadsExecutionState, config?: {
  onStatusEvent?: (category: AppStatusCategory, message: string) => void;
  onHeadedManualActive?: () => void;
}) {
  const { registerBackgroundDownload, pushNotification } = useAppStatus();
  const { activeJobIdRef, replacementDecisionRef } = state;
  const summary = useSyncExternalStore(state.summary.subscribe, state.summary.read, state.summary.read);
  const statusCard = useSyncExternalStore(state.statusCard.subscribe, state.statusCard.read, state.statusCard.read);
  const filingReplyBusy = useSyncExternalStore(state.filingReplyBusy.subscribe, state.filingReplyBusy.read, state.filingReplyBusy.read);
  const { set: setSummary } = state.summary;
  const { set: setStatusCard } = state.statusCard;
  const { set: setFilingReplyBusy } = state.filingReplyBusy;
  const decideFiling = async (download: boolean) => {
    const prompt = state.summary.read().filingPrompt;
    if (!prompt || state.filingReplyBusy.read()) return;
    setFilingReplyBusy(true);
    try {
      await answerGstr3bFilingPrompt(prompt.jobId, prompt.decisionId, download);
      setSummary((current) => current.filingPrompt?.decisionId === prompt.decisionId
        ? { ...current, filingPrompt: undefined } : current);
    } catch (error) {
      pushNotification(error instanceof Error ? error.message : "Could not send the filing decision.", { severity: "error" });
    } finally {
      setFilingReplyBusy(false);
    }
  };

  const closeSummary = () => {
    if (summary.filingPrompt) {
      void decideFiling(false);
      return;
    }
    if (replacementDecisionRef.current) {
      replacementDecisionRef.current(false);
      replacementDecisionRef.current = null;
      return;
    }
    setSummary((current) => ({ ...current, isOpen: false }));
  };

  const decideActiveDownload = (replace: boolean) => {
    const resolve = replacementDecisionRef.current;
    replacementDecisionRef.current = null;
    resolve?.(replace);
  };

  const requestReplacementDecision = (conflict: ActiveDownloadConflict, completedBatches: number, totalBatches: number) => new Promise<boolean>((resolve) => {
    replacementDecisionRef.current = resolve;
    setSummary((current) => ({
      ...current,
      isOpen: true,
      isRunning: false,
      isCancelling: false,
      title: "Another download is running",
      message: `${activeDownloadLabel(conflict)} ${activePeriodsLabel(conflict.periods)} is already using this GST portal session.`,
      errors: [],
      completedBatches,
      totalBatches,
      activeDownload: conflict,
    }));
  });

  const stopAndWaitForRelease = async (conflict: ActiveDownloadConflict): Promise<boolean> => {
    setSummary((current) => ({ ...current, isCancelling: true, activeDownload: conflict }));
    try {
      await stopDownloadsJob(conflict.jobId);
      for (;;) {
        const active = await getDownloadsJob(conflict.jobId);
        const nextConflict: ActiveDownloadConflict = { ...conflict, status: active.status === "background" ? "background" : "running" };
        const finished = active.status === "done" || active.status === "error" || active.status === "stopped";
        if (finished && active.resourceReleased) {
          setSummary((current) => ({ ...current, activeDownload: undefined, isCancelling: false }));
          return true;
        }
        setSummary((current) => ({
          ...current,
          activeDownload: nextConflict,
          isCancelling: true,
          message: `${activeDownloadLabel(nextConflict)} ${activePeriodsLabel(nextConflict.periods)} is stopping.`,
        }));
        await sleep(1500);
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not stop the active download.";
      setSummary((current) => ({
        ...current,
        isCancelling: false,
        title: "Could not stop active download",
        message,
        errors: [message],
      }));
      setStatusCard({ tone: "error", title: "Active download still running", message });
      return false;
    }
  };

  const runBatches = async (options: {
    sessionId: string;
    batches: DownloadJobBatch[];
    selectedItems: DownloadSelectionItem[];
    conflictAction: DownloadConflictAction;
    onComplete?: (results: DownloadJobStatus["itemResults"]) => Promise<void> | void;
  }) => {
    const { batches, sessionId, onComplete, selectedItems, conflictAction } = options;
    if (state.summary.read().isRunning) return;

    let filesDownloaded = 0;
    let completedBatches = 0;
    let title = batches.length ? "Download complete" : "Nothing downloaded";
    let message = "";
    let stopped = false;
    let failure = false;
    let background = false;
    const errors = new Set<string>();
    const discardedDraftMessages = new Set<string>();
    const totals = { downloaded: 0, skipped: 0, skippedExisting: 0, overwritten: 0, failed: 0 };
    const items: DownloadJobStatus["itemResults"] = {};
    for (const item of selectedItems) {
      const skip = conflictAction === "skip" && item.state === "available";
      if (skip) totals.skippedExisting += 1;
      items[item.key] = {
        item: item.key, period: item.period, columnKey: item.columnKey,
        status: skip ? "skipped" : "queued", attempt: 0, source: "",
        message: skip ? "Existing file skipped." : "", error: "",
      };
    }
    const queue = batches.map((batch) => ({
      batch,
      batchItems: filterSelectionItemsForBatch(selectedItems, batch, conflictAction),
      recheck: false,
    }));
    setSummary({
      isOpen: true,
      isRunning: Boolean(queue.length),
      isCancelling: false,
      title: "Downloading selected returns",
      message: "Starting download pipeline...",
      errors: [],
      completedBatches: 0,
      totalBatches: queue.length,
      filesDownloaded: 0,
      stats: { ...totals },
      itemResults: { ...items },
    });
    setStatusCard({ tone: "working", title: "Downloading selected returns", message: "Preparing batches..." });
    config?.onStatusEvent?.("DOWNLOAD_PROGRESS", "Preparing download batches...");

    try {
      for (const { batch, batchItems, recheck } of queue) {
        if (state.summary.read().isCancelling) {
          stopped = true;
          break;
        }
        let job: DownloadJobStatus;
        const label = recheck ? "Rechecking pending GSTR-1 ZIP files" : `Downloading batch ${completedBatches + 1} of ${queue.length}`;
        for (;;) {
          try {
            job = await startDownloadsJob({
              sessionId,
              periods: batch.periods,
              browserDownloads: batch.browserDownloads,
              apiReturnTypes: batch.apiReturnTypes,
              selectedItems: batchItems,
              conflictAction,
              backgroundMode: completedBatches === queue.length - 1
                && !batch.apiReturnTypes.includes("GSTR1")
                && !Object.values(items).some(isPendingBrowserGstr1)
                ? "detach" : "wait",
              gstr1BrowserGeneration: recheck ? "recheck" : "defer",
              reviewGstr3bFiling: batch.apiReturnTypes.includes("GSTR3B"),
            });
            break;
          } catch (error) {
            const conflict = activeDownloadConflict(error);
            if (!conflict) throw error;
            const replace = await requestReplacementDecision(conflict, completedBatches, queue.length);
            if (!replace) {
              setSummary((current) => ({ ...current, isOpen: false, activeDownload: undefined }));
              setStatusCard({ tone: "idle", title: "Download kept running", message: "Your new selection is still available." });
              return;
            }
            if (!await stopAndWaitForRelease(conflict)) return;
          }
        }

        activeJobIdRef.current = job.jobId;
        if (state.summary.read().isCancelling && job.status === "running") await stopDownloadsJob(job.jobId);
        let batchFilesDownloaded = 0;
        let releaseDeadline: number | undefined;
        for (;;) {
          batchFilesDownloaded = Math.max(batchFilesDownloaded, job.filesDownloaded, job.files.length);
          const filingPrompt = job.filingPrompt && {
            jobId: job.jobId, decisionId: job.filingPrompt.decisionId, retrySave: job.filingPrompt.retrySave,
            message: job.filingPrompt.retrySave ? "The file is currently in use. Close it and try again." : `GSTR-3B for ${activePeriodsLabel([job.filingPrompt.period])} appears to be a draft. Fulminate could not confirm filing from the downloaded data. Do you want to save it anyway?`,
          };
          const batchMessage = job.message || label;
          setSummary((current) => ({
            ...current,
            isOpen: current.isOpen || Boolean(filingPrompt),
            filingPrompt,
            message: batchMessage,
            errors: [...new Set([...errors, ...job.errors])],
            filesDownloaded: filesDownloaded + batchFilesDownloaded,
            itemResults: { ...items, ...job.itemResults },
          }));
          setStatusCard({ tone: "working", title: label, message: batchMessage });
          config?.onStatusEvent?.("DOWNLOAD_PROGRESS", batchMessage);

          if (job.status === "background" || (job.status !== "running" && job.resourceReleased)) break;
          if (job.status !== "running") {
            releaseDeadline ??= Date.now() + RESOURCE_RELEASE_TIMEOUT_MS;
            if (Date.now() >= releaseDeadline) break;
          }
          await sleep(job.status === "running" ? 1500 : 150);
          job = await getDownloadsJob(job.jobId);
        }

        activeJobIdRef.current = null;
        filesDownloaded += batchFilesDownloaded;
        Object.assign(items, job.itemResults);
        job.errors.forEach((error) => errors.add(error));
        draftDiscardMessages(job.itemResults).forEach((draft) => discardedDraftMessages.add(draft));
        totals.downloaded += job.stats?.downloaded ?? 0;
        totals.skippedExisting += job.stats?.skippedExisting ?? 0;
        totals.skipped += job.stats?.skipped ?? 0;
        totals.overwritten += job.stats?.overwritten ?? 0;
        totals.failed += job.stats?.failed ?? Object.values(job.itemResults).filter((item) => item.status === "failed").length;

        if (job.status === "background") {
          registerBackgroundDownload(job.jobId, job.message || "Background download running.");
          background = true;
          break;
        }
        if (job.status === "stopped" || state.summary.read().isCancelling) {
          stopped = true;
          message = job.status === "stopped" ? job.message : "";
          break;
        }
        if (!job.resourceReleased) {
          throw new Error("The GST portal is still busy. Wait for it to release before retrying.");
        }
        if (job.status !== "done" && !job.completedWithItemErrors) {
          throw new Error(job.errors[0] || job.message || "Download job failed.");
        }

        completedBatches += 1;
        if (!recheck && completedBatches === queue.length) {
          const pendingItems = selectedItems.filter((item) => isPendingBrowserGstr1(items[item.key]));
          if (pendingItems.length) {
            queue.push({
              batch: {
                periods: pendingItems.map((item) => item.period),
                browserDownloads: [["GSTR1", "zip"]],
                apiReturnTypes: [],
                signature: "GSTR1 ZIP",
              },
              batchItems: pendingItems,
              recheck: true,
            });
          }
        }
        setSummary((current) => ({
          ...current, completedBatches, totalBatches: queue.length, stats: { ...totals },
        }));
      }

      if (!batches.length) {
        message = totals.skippedExisting ? `Skipped ${totals.skippedExisting} existing selection(s).` : "No actionable downloads were generated from the current selection.";
      } else if (stopped) {
        title = "Download stopped";
        message ||= "Download stopped by user.";
      } else if (background) {
        title = "Background downloads running";
        message = "Waiting for generated files in background.";
      } else {
        const pending = Object.values(items).filter((item) => item.status === "pending").length;
        const issues = totals.failed > 0 || errors.size > 0 || Object.values(items).some((item) => item.status === "unavailable");
        title = issues ? "Download complete with issues" : pending ? "Some returns are pending at GST" : "Download complete";
        message = [
          `Finished ${completedBatches} batch(s).`,
          totals.failed ? `${totals.failed} item(s) failed.` : "",
          pending ? `${pending} item(s) are still pending at GST.` : "",
        ].filter(Boolean).join(" ");
      }
    } catch (error) {
      message = error instanceof Error ? error.message : "Download execution failed.";
      if (message === "headed_manual_active") {
        setSummary((current) => ({ ...current, isRunning: false, isCancelling: false }));
        setStatusCard({ tone: "idle", title: "Ready", message: "Manual browser is active." });
        config?.onHeadedManualActive?.();
        return;
      }
      failure = true;
      title = filesDownloaded > 0 ? "Download partially completed" : "Download failed";
      errors.add(message);
    } finally {
      activeJobIdRef.current = null;
    }

    setSummary((current) => ({
      ...current,
      isOpen: current.isOpen && (!background || errors.size > 0),
      isRunning: false,
      isCancelling: false,
      title,
      message,
      errors: [...errors],
      completedBatches,
      filesDownloaded,
      stats: { ...totals },
      itemResults: { ...items },
      filingPrompt: undefined,
    }));
    setStatusCard({ tone: errors.size || totals.failed ? "error" : stopped ? "idle" : "success", title, message });
    config?.onStatusEvent?.(failure ? "GENERAL_ERROR" : "DOWNLOAD_PROGRESS", message);
    await onComplete?.(items);
    await notifyDiscardedGstr3bDrafts(discardedDraftMessages, pushNotification);
  };

  const cancelActiveDownload = async () => {
    const activeJobId = activeJobIdRef.current;
    if (!state.summary.read().isRunning) return;
    setSummary((current) => ({
      ...current,
      isCancelling: true,
      message: current.message || "Stopping download...",
    }));
    if (activeJobId) await stopDownloadsJob(activeJobId);
  };

  return {
    summary,
    statusCard,
    closeSummary,
    cancelActiveDownload,
    decideFiling,
    filingReplyBusy,
    keepActiveDownload: () => decideActiveDownload(false),
    replaceActiveDownload: () => decideActiveDownload(true),
    runBatches,
  };
}
