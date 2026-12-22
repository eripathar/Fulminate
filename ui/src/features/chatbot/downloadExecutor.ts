import {
  connectDownloads,
  fetchDownloadsMatrix,
  getDownloadsJob,
  startDownloadsJob,
} from "../downloads/api";
import {
  buildDownloadBatchesForItems,
  buildSelectionItems,
  filterSelectionItemsForBatch,
  makeSelectionKey,
} from "../downloads/downloadSelection";
import type { DownloadSelectionKey } from "../downloads/records";
import type { SelectedClient } from "../clients/records";

const POLL_INTERVAL_MS = 900;

function sleep(): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, POLL_INTERVAL_MS));
}

function toPeriodToken(month: string): string {
  return `${month.slice(5, 7)}${month.slice(0, 4)}`;
}

function buildPeriodSet(fromMonth: string, toMonth: string): Set<string> {
  const periods = new Set<string>();
  let cursor = new Date(`${fromMonth}-01T00:00:00`);
  const end = new Date(`${toMonth}-01T00:00:00`);
  while (cursor <= end) {
    periods.add(toPeriodToken(`${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, "0")}`));
    cursor = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1);
  }
  return periods;
}

export async function runChatDownloads(args: {
  client: SelectedClient;
  fromMonth: string;
  toMonth: string;
  formats: string[];
  allData: boolean;
  onConnected: (payload: { sessionId: string; gstin: string; gstinFolder: string }) => void;
  onJobChange: (jobId: string | null) => void;
  onProgress: (message: string) => void;
}): Promise<string> {
  let sessionId = args.client.sessionId ?? "";
  let gstinFolder = args.client.gstinFolder;
  let gstin = args.client.gstin;

  if (!sessionId || !gstinFolder) {
    const gstLogin = args.client.logins.find(
      (login) => login.portalType === "GST" && login.status === "active",
    );
    if (!gstLogin) {
      throw new Error("The selected client has no active GST login.");
    }
    args.onProgress("Connecting to the GST portal...");
    const connected = await connectDownloads({
      clientId: args.client.clientId,
      loginId: gstLogin.loginId,
      gstin,
      gstinFolder,
    });
    sessionId = connected.sessionId;
    gstin = connected.gstin || gstin;
    gstinFolder = connected.gstinFolder || gstinFolder;
    args.onConnected(connected);
  }

  const matrix = await fetchDownloadsMatrix({ gstinFolder, gstin });
  const periods = buildPeriodSet(args.fromMonth, args.toMonth);
  const requestedFormats = new Set(args.formats);
  const selection = new Set<DownloadSelectionKey>();

  for (const year of matrix.financialYears) {
    for (const row of year.rows) {
      if (!periods.has(row.period)) {
        continue;
      }
      for (const [columnKey, cell] of Object.entries(row.cells)) {
        const requested = args.allData || requestedFormats.has(columnKey);
        if (requested && cell.actionable && !cell.disabled && cell.state !== "available") {
          selection.add(makeSelectionKey(row.period, columnKey));
        }
      }
    }
  }

  if (!selection.size) {
    return "Nothing to download. The requested eligible files are already available or unavailable for this period.";
  }

  const items = buildSelectionItems(matrix, selection);
  const batches = buildDownloadBatchesForItems(items, "skip");
  let downloaded = 0;

  for (const batch of batches) {
    args.onProgress(`Starting download batch for ${batch.periods.join(", ")}...`);
    let job = await startDownloadsJob({
      sessionId,
      periods: batch.periods,
      browserDownloads: batch.browserDownloads,
      apiReturnTypes: batch.apiReturnTypes,
      selectedItems: filterSelectionItemsForBatch(items, batch, "skip"),
      conflictAction: "skip",
      backgroundMode: "wait",
    });
    args.onJobChange(job.jobId);
    while (job.status === "running" || job.status === "background") {
      args.onProgress(job.message || "Downloading...");
      await sleep();
      job = await getDownloadsJob(job.jobId);
    }
    args.onJobChange(null);
    if (job.status !== "done" || job.errors.length || (job.stats?.failed ?? 0) > 0) {
      throw new Error(job.errors[0] || job.message || "Download failed. Conso was not started.");
    }
    downloaded += job.stats?.downloaded ?? job.filesDownloaded;
  }

  return `Download complete. ${downloaded} file${downloaded === 1 ? "" : "s"} added.`;
}
