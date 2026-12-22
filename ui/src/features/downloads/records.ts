export type DownloadCellState = "available" | "partial" | "missing" | "corrupt" | "placeholder" | "disabled";

export type DownloadMatrixGroupColumn = {
  key: string;
  label: string;
  actionable: boolean;
  visible: boolean;
  phase: string;
};

export type DownloadMatrixGroup = {
  groupLabel: string;
  columns: DownloadMatrixGroupColumn[];
};

export type DownloadMatrixCell = {
  state: DownloadCellState;
  actionable: boolean;
  disabled: boolean;
  selected: boolean;
  phase: string;
  meta: {
    fileCount?: number;
    files?: Array<{
      filePath: string;
      artifactId?: string;
      fileName: string;
      fileSizeBytes: number;
      healthState: string;
      lastSeenAt: string | null;
      deletedAt: string | null;
    }>;
    checkedAt?: string | null;
    coverage?: "complete" | "partial" | null;
    rows?: number;
  } | null;
};

export type DownloadMatrixMonthRow = {
  period: string;
  label: string;
  cells: Record<string, DownloadMatrixCell>;
};

export type DownloadMatrixFinancialYear = {
  fy: string;
  label: string;
  annualCells?: Record<string, DownloadMatrixCell>;
  columnSummaries: Record<
    string,
    {
      availableCount: number;
      totalCount: number;
      isPartial: boolean;
    }
  >;
  rows: DownloadMatrixMonthRow[];
};

export type DownloadsMatrix = {
  gstinFolder: string;
  revision: string;
  syncInProgress: boolean;
  lastSyncedAt: string | null;
  lastError: string;
  indexState?: string;
  scanStatus?: string;
  sysgenPreparation?: Record<string, number>;
  groups: DownloadMatrixGroup[];
  financialYears: DownloadMatrixFinancialYear[];
};

export type DownloadsConnectResponse = {
  sessionId: string;
  status: string;
  gstin: string;
  gstinFolder: string;
};

export type DownloadsSyncResponse = {
  gstinFolder: string;
  status: string;
};

export type DownloadJobStatus = {
  indexError?: string;
  completedWithItemErrors?: boolean;
  jobId: string;
  status: "running" | "background" | "done" | "error" | "stopped";
  filesDownloaded: number;
  files: string[];
  message: string;
  errors: string[];
  completedLabels: string[];
  filingPrompt?: { decisionId: string; period: string; retrySave?: boolean };
  stats?: {
    downloaded: number;
    skippedExisting: number;
    skipped?: number;
    overwritten: number;
    failed: number;
  };
  itemResults: Record<string, {
    item: string;
    period: string;
    columnKey: string;
    status: string;
    attempt: number;
    source: string;
    message: string;
    error: string;
  }>;
  resourceReleased: boolean;
};

export type DownloadSelectionKey = `${string}:${string}`;

export type DownloadJobBatch = {
  periods: string[];
  browserDownloads: string[][];
  apiReturnTypes: string[];
  signature: string;
};

export type DownloadSelectionItem = {
  key: DownloadSelectionKey;
  period: string;
  periodLabel: string;
  fy: string;
  columnKey: string;
  columnLabel: string;
  groupLabel: string;
  state: DownloadCellState;
  hasExistingResult: boolean;
  existingFiles: Array<{
    filePath: string;
    fileName: string;
    fileSizeBytes: number;
    healthState: string;
  }>;
};

export type DownloadConflictAction = "skip" | "overwrite";

export type LedgerKind = "ECL" | "ECRL" | "ECRR";

export type LedgerExportJobStatus = {
  jobId: string;
  status: string;
  message: string;
  outputPath?: string;
  outputName?: string;
  errors: string[];
};
