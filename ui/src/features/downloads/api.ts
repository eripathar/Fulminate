import { ApiError, requestJson } from "../../api/client";
import { openOutputPath } from "../../shared/openOutputPath";
import type {
  DownloadConflictAction,
  DownloadJobStatus,
  LedgerExportJobStatus,
  LedgerKind,
  DownloadSelectionItem,
  DownloadsConnectResponse,
  DownloadsMatrix,
  DownloadsSyncResponse,
} from "./records";
type DownloadMatrixApiResponse = {
  gstin_folder: string;
  revision: string;
  sync_in_progress: boolean;
  last_synced_at: string | null;
  last_error: string;
  index_state?: string;
  scan_status?: string;
  sysgen_preparation?: DownloadsMatrix["sysgenPreparation"];
  groups: Array<{
    group_label: string;
    columns: Array<{
      key: string;
      label: string;
      actionable: boolean;
      visible?: boolean;
      phase: string;
    }>;
  }>;
  financial_years: Array<{
    fy: string;
    label: string;
    annual_cells?: Record<string, { state: DownloadsMatrix["financialYears"][number]["rows"][number]["cells"][string]["state"]; actionable: boolean; disabled: boolean; selected: boolean; phase: string; meta: { file_count?: number; files?: Array<{ file_path: string; file_name: string; file_size_bytes: number; health_state: string; last_seen_at: string | null; deleted_at: string | null }> } | null }>;
    column_summaries: Record<
      string,
      {
        available_count: number;
        total_count: number;
        is_partial: boolean;
      }
    >;
    rows: Array<{
      period: string;
      label: string;
      cells: Record<
        string,
        {
          state: DownloadsMatrix["financialYears"][number]["rows"][number]["cells"][string]["state"];
          actionable: boolean;
          disabled: boolean;
          selected: boolean;
          phase: string;
          meta: {
            file_count?: number;
            files?: Array<{
              file_path: string;
              artifact_id?: string;
              file_name: string;
              file_size_bytes: number;
              health_state: string;
              last_seen_at: string | null;
              deleted_at: string | null;
            }>;
            checked_at?: string | null;
            coverage?: "complete" | "partial" | null;
            rows?: number;
          } | null;
        }
      >;
    }>;
  }>;
};

type DownloadsConnectApiResponse = {
  session_id: string;
  status: string;
  gstin: string;
  gstin_folder: string;
};

type DownloadsSyncApiResponse = {
  gstin_folder: string;
  status: string;
};

type DownloadJobApiResponse = {
  index_error?: string;
  completed_with_item_errors?: boolean;
  job_id: string;
  status: string;
  files_downloaded: number;
  files: string[];
  message: string;
  errors: string[];
  completed_labels?: string[];
  filing_prompt?: { decision_id: string; period: string; retry_save?: boolean } | null;
  stats?: {
    downloaded: number;
    skipped_existing: number;
    skipped?: number;
    overwritten: number;
    failed: number;
  } | null;
  item_results?: Record<string, {
    item: string;
    period: string;
    column_key: string;
    status: string;
    attempt: number;
    source: string;
    message: string;
    error: string;
  }>;
  resource_released?: boolean;
};

export type ActiveDownloadConflict = {
  jobId: string;
  status: "running" | "background";
  returnKeys: string[];
  periods: string[];
};

export function activeDownloadConflict(error: unknown): ActiveDownloadConflict | null {
  if (!(error instanceof ApiError) || error.status !== 409 || !error.detail || typeof error.detail !== "object") {
    return null;
  }
  const detail = error.detail as { code?: unknown; active_download?: unknown };
  if (detail.code !== "resource_busy" || !detail.active_download || typeof detail.active_download !== "object") {
    return null;
  }
  const active = detail.active_download as Record<string, unknown>;
  const jobId = typeof active.job_id === "string" ? active.job_id : "";
  const status = active.status === "running" || active.status === "background" ? active.status : "";
  if (!jobId || !status) return null;
  return {
    jobId,
    status,
    returnKeys: Array.isArray(active.return_keys) ? active.return_keys.filter((value): value is string => typeof value === "string") : [],
    periods: Array.isArray(active.periods) ? active.periods.filter((value): value is string => typeof value === "string") : [],
  };
}

function mapDownloadJobStatus(status: string): DownloadJobStatus["status"] {
  if (status === "running" || status === "background" || status === "done" || status === "error" || status === "stopped") {
    return status;
  }
  return "error";
}

type LedgerExportJobApiResponse = {
  job_id: string;
  status: string;
  message: string;
  output_path?: string | null;
  output_name?: string | null;
  errors: string[];
};

export function mapDownloadsMatrix(response: DownloadMatrixApiResponse): DownloadsMatrix {
  return {
    gstinFolder: response.gstin_folder,
    revision: response.revision,
    syncInProgress: response.sync_in_progress,
    lastSyncedAt: response.last_synced_at,
    lastError: response.last_error,
    indexState: response.index_state ?? "ready",
    scanStatus: response.scan_status ?? "idle",
    sysgenPreparation: response.sysgen_preparation,
    groups: response.groups.map((group) => ({
      groupLabel: group.group_label,
      columns: group.columns.map((column) => ({
        key: column.key,
        label: column.label,
        actionable: column.actionable,
        visible: column.visible !== false,
        phase: column.phase,
      })),
    })),
    financialYears: response.financial_years.map((year) => ({
      fy: year.fy,
      label: year.label,
      annualCells: Object.fromEntries(Object.entries(year.annual_cells ?? {}).map(([key, cell]) => [key, {
        state: cell.state, actionable: cell.actionable, disabled: cell.disabled, selected: cell.selected, phase: cell.phase,
        meta: cell.meta ? { fileCount: cell.meta.file_count, files: (cell.meta.files ?? []).map((file) => ({
          filePath: file.file_path, fileName: file.file_name, fileSizeBytes: file.file_size_bytes,
          healthState: file.health_state, lastSeenAt: file.last_seen_at, deletedAt: file.deleted_at,
        })) } : null,
      }])),
      columnSummaries: Object.fromEntries(
        Object.entries(year.column_summaries ?? {}).map(([key, summary]) => [
          key,
          {
            availableCount: summary.available_count,
            totalCount: summary.total_count,
            isPartial: summary.is_partial,
          },
        ]),
      ),
      rows: year.rows.map((row) => ({
        period: row.period,
        label: row.label,
        cells: Object.fromEntries(
          Object.entries(row.cells).map(([key, cell]) => [
            key,
            {
              state: cell.state,
              actionable: cell.actionable,
              disabled: cell.disabled,
              selected: cell.selected,
              phase: cell.phase,
              meta: cell.meta
                ? {
                    fileCount: cell.meta.file_count,
                    files: (cell.meta.files ?? []).map((file) => ({
                      filePath: file.file_path,
                      artifactId: file.artifact_id,
                      fileName: file.file_name,
                      fileSizeBytes: file.file_size_bytes,
                      healthState: file.health_state,
                      lastSeenAt: file.last_seen_at,
                      deletedAt: file.deleted_at,
                    })),
                    checkedAt: cell.meta.checked_at ?? null,
                    coverage: cell.meta.coverage ?? null,
                    rows: cell.meta.rows,
                  }
                : null,
            },
          ]),
        ),
      })),
    })),
  };
}

function mapJob(response: DownloadJobApiResponse): DownloadJobStatus {
  return {
    indexError: response.index_error ?? "",
    completedWithItemErrors: response.completed_with_item_errors === true,
    jobId: response.job_id,
    status: mapDownloadJobStatus(response.status),
    filesDownloaded: response.files_downloaded,
    files: response.files,
    message: response.message,
    errors: response.errors,
    completedLabels: response.completed_labels ?? [],
    filingPrompt: response.filing_prompt
      ? { decisionId: response.filing_prompt.decision_id, period: response.filing_prompt.period, retrySave: response.filing_prompt.retry_save }
      : undefined,
    stats: response.stats
      ? {
          downloaded: response.stats.downloaded,
          skippedExisting: response.stats.skipped_existing,
          skipped: response.stats.skipped,
          overwritten: response.stats.overwritten,
          failed: response.stats.failed,
        }
      : undefined,
    itemResults: Object.fromEntries(
      Object.entries(response.item_results ?? {}).map(([key, item]) => [
        key,
        {
          item: item.item,
          period: item.period,
          columnKey: item.column_key,
          status: item.status,
          attempt: item.attempt,
          source: item.source,
          message: item.message,
          error: item.error,
        },
      ]),
    ),
    resourceReleased: response.resource_released === true,
  };
}

function mapLedgerExportJob(response: LedgerExportJobApiResponse): LedgerExportJobStatus {
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    outputPath: response.output_path ?? undefined,
    outputName: response.output_name ?? undefined,
    errors: response.errors,
  };
}

export async function fetchDownloadsMatrix(params: { gstinFolder?: string; gstin?: string }): Promise<DownloadsMatrix> {
  const query = new URLSearchParams();
  if (params.gstinFolder) {
    query.set("gstin_folder", params.gstinFolder);
  }
  if (params.gstin) {
    query.set("gstin", params.gstin);
  }
  const response = await requestJson<DownloadMatrixApiResponse>(`/api/downloads/matrix?${query.toString()}`);
  return mapDownloadsMatrix(response);
}

export async function triggerDownloadsSync(params: { gstinFolder?: string; gstin?: string; rebuildIndex?: boolean }): Promise<DownloadsSyncResponse> {
  const response = await requestJson<DownloadsSyncApiResponse>("/api/downloads/sync", {
    method: "POST",
    body: JSON.stringify({
      gstin_folder: params.gstinFolder ?? "",
      gstin: params.gstin ?? "",
      rebuild_index: params.rebuildIndex ?? false,
    }),
  });
  return {
    gstinFolder: response.gstin_folder,
    status: response.status,
  };
}

export async function waitForDownloadsRescan(params: { gstinFolder?: string; gstin?: string }): Promise<void> {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, 1000));
    const matrix = await fetchDownloadsMatrix(params);
    if (matrix.scanStatus === "completed") return;
    if (matrix.scanStatus === "failed") throw new Error(matrix.lastError || "Rescan could not finish.");
  }
  throw new Error("Rescan is taking longer than expected. Check Downloads for its status.");
}

export async function connectDownloads(params: { clientId: string; loginId: string; gstin?: string; gstinFolder?: string }): Promise<DownloadsConnectResponse> {
  const response = await requestJson<DownloadsConnectApiResponse>("/api/downloads/connect", {
    method: "POST",
    body: JSON.stringify({
      client_id: params.clientId,
      login_id: params.loginId,
      gstin: params.gstin ?? "",
      gstin_folder: params.gstinFolder ?? "",
    }),
  });
  return {
    sessionId: response.session_id,
    status: response.status,
    gstin: response.gstin,
    gstinFolder: response.gstin_folder,
  };
}

export async function startDownloadsJob(payload: {
  sessionId: string;
  periods: string[];
  browserDownloads: string[][];
  apiReturnTypes: string[];
  selectedItems: DownloadSelectionItem[];
  conflictAction: DownloadConflictAction;
  backgroundMode?: "wait" | "detach";
  gstr1BrowserGeneration?: "defer" | "recheck";
  reviewGstr3bFiling?: boolean;
}): Promise<DownloadJobStatus> {
  const response = await requestJson<DownloadJobApiResponse>("/download/start", {
    method: "POST",
    body: JSON.stringify({
      session_id: payload.sessionId,
      periods: payload.periods,
      browser_downloads: payload.browserDownloads,
      api_return_types: payload.apiReturnTypes,
      selected_items: payload.selectedItems.map((item) => ({
        period: item.period,
        column_key: item.columnKey,
        state: item.state,
        existing_files: item.existingFiles.map((file) => ({
          file_path: file.filePath,
          file_name: file.fileName,
          file_size_bytes: file.fileSizeBytes,
          health_state: file.healthState,
        })),
      })),
      conflict_action: payload.conflictAction,
      background_mode: payload.backgroundMode ?? "wait",
      gstr1_browser_generation: payload.gstr1BrowserGeneration,
      review_gstr3b_filing: payload.reviewGstr3bFiling ?? false,
    }),
  });
  return mapJob(response);
}

export async function getDownloadsJob(jobId: string): Promise<DownloadJobStatus> {
  const response = await requestJson<DownloadJobApiResponse>(`/download/status/${jobId}`);
  return mapJob(response);
}

export async function stopDownloadsJob(jobId: string): Promise<{ status: string }> {
  return requestJson<{ status: string }>(`/download/stop/${jobId}`, {
    method: "POST",
  });
}

export async function answerGstr3bFilingPrompt(jobId: string, decisionId: string, download: boolean): Promise<void> {
  await requestJson(`/download/filing-decision/${encodeURIComponent(jobId)}`, {
    method: "POST",
    body: JSON.stringify({ decision_id: decisionId, choice: download ? "download" : "skip" }),
  });
}

export async function openDownloadsPath(path: string, baseDir: string): Promise<void> {
  await openOutputPath(path, baseDir);
}

export async function startLedgerExportJob(payload: {
  baseDir: string;
  gstinFolder: string;
  ledgerKind: LedgerKind;
  periods: string[];
  hideFullZeroColumns?: boolean;
  hideTotalColumns?: boolean;
  colorful?: boolean;
}): Promise<LedgerExportJobStatus> {
  const response = await requestJson<LedgerExportJobApiResponse>("/api/ledgers/export", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      ledger_kind: payload.ledgerKind,
      periods: payload.periods,
      hide_full_zero_columns: payload.hideFullZeroColumns ?? false,
      hide_total_columns: payload.hideTotalColumns ?? false,
      colorful: payload.colorful ?? false,
    }),
  });
  return mapLedgerExportJob(response);
}

export async function getLedgerExportJob(jobId: string): Promise<LedgerExportJobStatus> {
  const response = await requestJson<LedgerExportJobApiResponse>(`/api/ledgers/export/${jobId}`);
  return mapLedgerExportJob(response);
}
