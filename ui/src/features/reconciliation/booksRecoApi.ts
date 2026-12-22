import type { WorkflowProgress } from "../../shared/workflowProgress";
import { requestFormData, requestJson } from "../../api/client";
import type { BooksRecoKind } from "./booksRecoConfig";
import type { RecoJobStatus, RecoPayload, RecoRunResult } from "./records";
import type {
  PurchaseReviewState,
  TallyImportResult,
  UploadedInputFile,
} from "./purchaseRecoRecords";
import type { RecoSettingsMap } from "./recoSettingsRecords";
export { openOutputPath as openRecoPath } from "../../shared/openOutputPath";

type UploadedInputApiResponse = {
  stored_path: string;
  file_name: string;
  sheet_names: string[];
};

type TallyImportApiResponse = {
  import_ref: string;
  periods: string[];
  summary: string;
  row_count: number;
  warning?: string;
};

type RecoApiResponse = {
  status: string;
  message: string;
  errors?: string[];
  warnings?: string[];
  available_actions?: string[];
  data?: {
    reco_kind: string;
    output_path?: string | null;
    sheet_names?: string[];
    periods?: string[];
    summary?: Record<string, number>;
    details?: Record<string, unknown>;
    review_state?: Record<string, unknown>;
  };
};

type RecoJobApiResponse = {
  progress?: WorkflowProgress | null;
  job_id: string;
  status: string;
  message: string;
  last_message: string;
  messages?: string[];
  errors?: string[];
  warnings?: string[];
  available_actions?: string[];
  data?: RecoApiResponse;
};

type DownloadStartResponse = {
  progress?: WorkflowProgress | null;
  job_id: string;
  status: string;
  files_downloaded: number;
  files: string[];
  message: string;
  errors: string[];
};

type DownloadJobResponse = DownloadStartResponse & { index_error?: string };

function mapRecoPayload(data?: RecoApiResponse["data"]): RecoPayload | undefined {
  if (!data) {
    return undefined;
  }
  return {
    recoKind: data.reco_kind,
    outputPath: data.output_path ?? null,
    sheetNames: data.sheet_names ?? [],
    periods: data.periods ?? [],
    summary: data.summary ?? {},
    details: data.details ?? {},
    reviewState: data.review_state ?? {},
  };
}

function mapRecoResult(response: RecoApiResponse): RecoRunResult {
  return {
    status: response.status,
    message: response.message,
    errors: response.errors ?? [],
    warnings: response.warnings ?? [],
    data: mapRecoPayload(response.data),
  };
}

export async function uploadBooksRecoInput(payload: {
  baseDir: string;
  gstinFolder: string;
  kind: string;
  file: File;
}): Promise<UploadedInputFile> {
  const formData = new FormData();
  formData.append("base_dir", payload.baseDir);
  formData.append("gstin_folder", payload.gstinFolder);
  formData.append("kind", payload.kind);
  formData.append("file", payload.file);
  const response = await requestFormData<UploadedInputApiResponse>("/api/reco/input/upload", formData, { method: "POST" });
  return {
    storedPath: response.stored_path,
    fileName: response.file_name,
    sheetNames: response.sheet_names,
  };
}

export async function createBooksRecoTemplate(payload: {
  recoKind: BooksRecoKind;
  baseDir: string;
  gstinFolder: string;
}): Promise<UploadedInputFile> {
  const response = await requestJson<UploadedInputApiResponse>("/api/reco/template", {
    method: "POST",
    body: JSON.stringify({
      reco_kind: payload.recoKind,
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
    }),
  });
  return {
    storedPath: response.stored_path,
    fileName: response.file_name,
    sheetNames: response.sheet_names,
  };
}

export async function selectExistingBooksRecoInput(payload: {
  baseDir: string;
  gstinFolder: string;
  path: string;
  recoKind?: BooksRecoKind;
}): Promise<UploadedInputFile> {
  const response = await requestJson<UploadedInputApiResponse>("/api/reco/input/select-existing", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      path: payload.path,
      reco_kind: payload.recoKind ?? "",
    }),
  });
  return {
    storedPath: response.stored_path,
    fileName: response.file_name,
    sheetNames: response.sheet_names,
  };
}

export async function importTallyPurchaseRows(payload: {
  gstinFolder: string;
  b2bPath: string;
  b2bSheet: string;
  cdnPath?: string;
  cdnSheet?: string;
  ignoreReverseCharge: boolean;
}): Promise<TallyImportResult> {
  const response = await requestJson<TallyImportApiResponse>("/api/reco/tally-import", {
    method: "POST",
    body: JSON.stringify({
      gstin_folder: payload.gstinFolder,
      b2b_path: payload.b2bPath,
      b2b_sheet: payload.b2bSheet,
      cdn_path: payload.cdnPath ?? null,
      cdn_sheet: payload.cdnSheet ?? null,
      ignore_reverse_charge: payload.ignoreReverseCharge,
    }),
  });
  return {
    importRef: response.import_ref,
    periods: response.periods,
    summary: response.summary,
    rowCount: response.row_count,
    warning: response.warning ?? "",
  };
}

function buildBooksRecoBody(payload: {
  recoKind: BooksRecoKind;
  baseDir: string;
  gstinFolder: string;
  fy: string;
  periods: string[];
  purchaseRegisterPath?: string; annual8aPaths?: string[];
  purchaseRows?: Record<string, unknown>[];
  purchaseImportRef?: string;
  purchaseSheetName?: string;
  purchaseHeaderRow?: number;
  purchaseColumnMapping?: Record<string, number>;
  gstr1Paths?: string[];
  gstr2bPaths?: string[];
  gstr3bPaths?: string[];
  reviewState?: PurchaseReviewState;
  algoConfig: RecoSettingsMap;
  allowMissingPeriods?: boolean;
}) {
  return {
    reco_kind: payload.recoKind,
    base_dir: payload.baseDir,
    gstin_folder: payload.gstinFolder,
    fy: payload.fy,
    periods: payload.periods,
    purchase_register_xlsx: payload.recoKind === "gstr8a_vs_2b" ? null : (payload.purchaseRows?.length || payload.purchaseImportRef ? null : payload.purchaseRegisterPath ?? null),
    annual_8a_xlsx: payload.recoKind === "gstr8a_vs_2b" ? payload.purchaseRegisterPath ?? null : null, annual_8a_paths: payload.recoKind === "gstr8a_vs_2b" ? payload.annual8aPaths ?? [] : [],
    purchase_rows: payload.purchaseRows ?? [],
    purchase_import_ref: payload.purchaseImportRef ?? null,
    purchase_sheet_name: payload.purchaseSheetName ?? null,
    purchase_header_row: payload.purchaseHeaderRow ?? null,
    purchase_column_mapping: payload.purchaseColumnMapping ?? {},
    gstr1_paths: payload.gstr1Paths ?? [],
    gstr2b_paths: payload.gstr2bPaths ?? [],
    gstr3b_paths: payload.gstr3bPaths ?? [],
    review_state: payload.reviewState ?? {},
    algo_config: payload.algoConfig,
    allow_missing_periods: payload.allowMissingPeriods ?? false,
  };
}

export async function startBooksPrepareJob(payload: {
  recoKind: BooksRecoKind;
  baseDir: string;
  gstinFolder: string;
  fy: string;
  periods: string[];
  purchaseRegisterPath?: string; annual8aPaths?: string[];
  purchaseRows?: Record<string, unknown>[];
  purchaseImportRef?: string;
  purchaseSheetName?: string;
  purchaseHeaderRow?: number;
  purchaseColumnMapping?: Record<string, number>;
  gstr1Paths?: string[];
  gstr2bPaths?: string[];
  gstr3bPaths?: string[];
  algoConfig: RecoSettingsMap;
}): Promise<RecoJobStatus> {
  const response = await requestJson<RecoJobApiResponse>("/api/reco/prepare-job", {
    method: "POST",
    body: JSON.stringify(buildBooksRecoBody(payload)),
  });
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    lastMessage: response.last_message,
    messages: response.messages ?? [],
    progress: response.progress,
    errors: response.errors ?? [],
    warnings: response.warnings ?? [],
    data: response.data ? mapRecoResult(response.data) : undefined,
  };
}

export async function startBooksRecoJob(payload: {
  recoKind: BooksRecoKind;
  baseDir: string;
  gstinFolder: string;
  fy: string;
  periods: string[];
  purchaseRegisterPath?: string; annual8aPaths?: string[];
  purchaseRows?: Record<string, unknown>[];
  purchaseImportRef?: string;
  purchaseSheetName?: string;
  purchaseHeaderRow?: number;
  purchaseColumnMapping?: Record<string, number>;
  gstr1Paths?: string[];
  gstr2bPaths?: string[];
  gstr3bPaths?: string[];
  reviewState?: PurchaseReviewState;
  algoConfig: RecoSettingsMap;
  allowMissingPeriods?: boolean;
}): Promise<RecoJobStatus> {
  const response = await requestJson<RecoJobApiResponse>("/api/reco/run-job", {
    method: "POST",
    body: JSON.stringify(buildBooksRecoBody(payload)),
  });
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    lastMessage: response.last_message,
    messages: response.messages ?? [],
    progress: response.progress,
    errors: response.errors ?? [],
    warnings: response.warnings ?? [],
    data: response.data ? mapRecoResult(response.data) : undefined,
  };
}

export async function getBooksRecoJob(jobId: string): Promise<RecoJobStatus> {
  const response = await requestJson<RecoJobApiResponse>(`/api/reco/job/${jobId}`);
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    lastMessage: response.last_message,
    messages: response.messages ?? [],
    progress: response.progress,
    errors: response.errors ?? [],
    warnings: response.warnings ?? [],
    data: response.data ? mapRecoResult(response.data) : undefined,
  };
}

export async function stopRecoJob(jobId: string): Promise<RecoJobStatus> {
  const response = await requestJson<RecoJobApiResponse>(`/api/reco/stop/${jobId}`, {
    method: "POST",
  });
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    lastMessage: response.last_message,
    messages: response.messages ?? [],
    progress: response.progress,
    errors: response.errors ?? [],
    warnings: response.warnings ?? [],
    data: response.data ? mapRecoResult(response.data) : undefined,
  };
}

export async function startMissingPortalDownload(payload: {
  sessionId: string;
  periods: string[];
  returnType: "GSTR2B" | "GSTR1";
}): Promise<string> {
  const response = await requestJson<DownloadStartResponse>("/download/start", {
    method: "POST",
    body: JSON.stringify({
      session_id: payload.sessionId,
      periods: payload.periods,
      browser_downloads: [],
      api_return_types: [payload.returnType],
    }),
  });
  return response.job_id;
}

export async function getDownloadJob(jobId: string): Promise<DownloadJobResponse> {
  return requestJson<DownloadJobResponse>(`/download/status/${jobId}`);
}
