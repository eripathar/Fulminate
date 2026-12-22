import { requestFormData, requestJson } from "../../api/client";
import type { ConsoMissingPayload } from "../overview/consoRecords";
import type { ReturnCoverage, ReturnImportItem, ReturnImportResult, ReturnImportReview } from "./records";
import type { RecoReturnSourceType } from "./useSourceDataImport";

type ApiItem = {
  item_id: string;
  source_names: string[];
  source_details: { name: string; size: number; modified: string }[];
  source_sha256: string;
  label: string;
  return_type: string;
  file_format: string;
  gstin: string;
  period: string;
  period_label: string;
  destination_name: string;
  status: string;
  reason: string;
  requested_missing: boolean;
  selectable: boolean;
  selected_by_default: boolean;
  conflict_kind: string;
  existing_sha256: string;
};

function mapItem(item: ApiItem): ReturnImportItem {
  return {
    itemId: item.item_id,
    sourceNames: item.source_names ?? [],
    sourceDetails: item.source_details ?? [],
    sourceSha256: item.source_sha256 ?? "",
    label: item.label ?? "",
    returnType: item.return_type ?? "",
    fileFormat: item.file_format ?? "",
    gstin: item.gstin ?? "",
    period: item.period ?? "",
    periodLabel: item.period_label ?? "",
    destinationName: item.destination_name ?? "",
    status: item.status ?? "",
    reason: item.reason ?? "",
    requestedMissing: Boolean(item.requested_missing),
    selectable: Boolean(item.selectable),
    selectedByDefault: Boolean(item.selected_by_default),
    conflictKind: item.conflict_kind ?? "",
    existingSha256: item.existing_sha256 ?? "",
  };
}

function mapReview(response: {
  selected_dir: string;
  scanned_files: number;
  items: ApiItem[];
  summary: {
    valid: number;
    requested_missing: number;
    other_valid: number;
    invalid: number;
    already_imported: number;
    conflicts: number;
  };
}): ReturnImportReview {
  return {
    selectedDir: response.selected_dir,
    scannedFiles: response.scanned_files,
    items: (response.items ?? []).map(mapItem),
    summary: {
      valid: response.summary.valid,
      requestedMissing: response.summary.requested_missing,
      otherValid: response.summary.other_valid,
      invalid: response.summary.invalid,
      alreadyImported: response.summary.already_imported,
      conflicts: response.summary.conflicts,
    },
  };
}

export async function reviewReturnImport(payload: {
  baseDir: string;
  gstinFolder: string;
  sourceDir: string;
  missing: ConsoMissingPayload;
}): Promise<ReturnImportReview> {
  const response = await requestJson<{
    selected_dir: string;
    scanned_files: number;
    items: ApiItem[];
    summary: {
      valid: number;
      requested_missing: number;
      other_valid: number;
      invalid: number;
      already_imported: number;
      conflicts: number;
    };
  }>("/api/return-import/review", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      source_dir: payload.sourceDir,
      missing: payload.missing,
    }),
  });
  return mapReview(response);
}

export async function reviewUploadedReturnFiles(payload: {
  baseDir: string;
  gstinFolder: string;
  files: File[];
  missing: ConsoMissingPayload;
  returnType?: RecoReturnSourceType;
}): Promise<ReturnImportReview> {
  const formData = new FormData();
  formData.set("base_dir", payload.baseDir);
  formData.set("gstin_folder", payload.gstinFolder);
  formData.set("missing_json", JSON.stringify(payload.missing));
  formData.set("return_type", payload.returnType ?? "");
  payload.files.forEach((file) => formData.append("files", file, file.name));
  const response = await requestFormData<Parameters<typeof mapReview>[0]>(
    "/api/return-import/review-upload",
    formData,
    { method: "POST" },
  );
  return mapReview(response);
}

export async function executeReturnImport(payload: {
  baseDir: string;
  gstinFolder: string;
  sourceDir: string;
  missing: ConsoMissingPayload;
  selectedItemIds: string[];
  conflictAction: "skip" | "replace";
  returnType?: RecoReturnSourceType;
  save?: boolean;
}): Promise<ReturnImportResult> {
  const response = await requestJson<{
    imported_files: number;
    skipped_files: number;
    imported_by_label: Record<string, number>;
    messages: string[];
    remaining_missing: ConsoMissingPayload;
    temporary_paths?: string[];
    selected_names?: string[];
    saved?: boolean;
    index_error?: string;
    import_error?: string;
  }>("/api/return-import/execute", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      source_dir: payload.sourceDir,
      missing: payload.missing,
      selected_item_ids: payload.selectedItemIds,
      conflict_action: payload.conflictAction,
      return_type: payload.returnType ?? "",
      save: payload.save ?? true,
    }),
  });
  return {
    importedFiles: response.imported_files,
    skippedFiles: response.skipped_files,
    importedByLabel: response.imported_by_label ?? {},
    messages: response.messages ?? [],
    remainingMissing: response.remaining_missing ?? {},
    temporaryPaths: response.temporary_paths ?? [],
    selectedNames: response.selected_names ?? [],
    indexError: response.index_error ?? "",
    importError: response.import_error ?? "",
    saved: response.saved ?? true,
  };
}

export async function reviewReturnPaths(payload: {
  baseDir: string;
  gstinFolder: string;
  paths: string[];
  missing: ConsoMissingPayload;
  returnType: RecoReturnSourceType;
}): Promise<ReturnImportReview> {
  const response = await requestJson<Parameters<typeof mapReview>[0]>("/api/return-import/review-paths", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      paths: payload.paths,
      missing: payload.missing,
      return_type: payload.returnType,
    }),
  });
  return mapReview(response);
}

export async function getReturnCoverage(payload: {
  baseDir: string;
  gstinFolder: string;
  periods: string[];
  returnType: RecoReturnSourceType;
  allowGstr1Json?: boolean;
  requireSysgenPdf?: boolean;
  signal?: AbortSignal;
}): Promise<ReturnCoverage> {
  const response = await requestJson<{
    available_periods: string[];
    missing_periods: string[];
    available: number;
    total: number;
    index_state?: string;
  }>("/api/return-import/coverage", {
    method: "POST",
    signal: payload.signal,
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      periods: payload.periods,
      return_type: payload.returnType,
      allow_gstr1_json: payload.allowGstr1Json ?? true,
      require_sysgen_pdf: payload.requireSysgenPdf ?? false,
    }),
  });
  return {
    availablePeriods: response.available_periods ?? [],
    missingPeriods: response.missing_periods ?? [],
    available: response.available ?? 0,
    total: response.total ?? payload.periods.length,
    indexState: response.index_state ?? "ready",
  };
}

export async function cleanupUploadedReturnReview(sourceDir: string): Promise<void> {
  await requestJson<{ cleaned: boolean }>("/api/return-import/cleanup", {
    method: "POST",
    body: JSON.stringify({ source_dir: sourceDir }),
  });
}
