import { requestJson, ApiError } from "./client";
import { authorizeRemoteUpload, sendRemoteUploadSlot, getRemoteUpload, cancelRemoteUpload, type RemoteUpload } from "./remoteTransfers";
import { resolveRemoteCustomer } from "./remoteCustomer";
import { rememberProcessingInput } from "./remoteProcessingInputs";
import type * as LocalApi from "../features/returnImport/api";
import type { ReturnImportItem, ReturnImportReview } from "../features/returnImport/records";

type ApiItem = {
  item_id: string; source_names: string[];
  source_details: ReturnImportItem["sourceDetails"];
  source_sha256: string; label: string; return_type: string; file_format: string;
  gstin: string; period: string; period_label: string; destination_name: string;
  status: string; reason: string; requested_missing: boolean; selectable: boolean;
  selected_by_default: boolean; conflict_kind: string; existing_sha256: string;
};
type ApiReview = {
  upload_id: string; scanned_files: number; items: ApiItem[];
  summary: { valid: number; requested_missing: number; other_valid: number; invalid: number; already_imported: number; conflicts: number };
};
type ApiResult = {
  imported_files: number; skipped_files: number; imported_by_label?: Record<string, number>;
  messages?: string[]; remaining_missing?: Record<string, string[]>; input_ids?: string[];
  selected_names?: string[]; saved: boolean; index_error?: string; import_error?: string;
};

const uploadCustomers = new Map<string, string>();
const customerQuery = (clientId: string) => `?client_id=${encodeURIComponent(clientId)}`;

function canReconcile(cause: unknown): boolean {
  return cause instanceof ApiError ? cause.status === 0 || cause.status >= 500
    : cause instanceof TypeError || cause instanceof SyntaxError;
}

function mapReview(response: ApiReview): ReturnImportReview {
  return {
    // Existing screens hold this only as draft selection state. It is an opaque upload ID.
    selectedDir: response.upload_id,
    scannedFiles: response.scanned_files,
    items: response.items.map((item) => ({
      itemId: item.item_id, sourceNames: item.source_names ?? [], sourceDetails: item.source_details ?? [],
      sourceSha256: item.source_sha256 ?? "", label: item.label, returnType: item.return_type,
      fileFormat: item.file_format, gstin: item.gstin, period: item.period, periodLabel: item.period_label,
      destinationName: item.destination_name, status: item.status, reason: item.reason,
      requestedMissing: item.requested_missing, selectable: item.selectable,
      selectedByDefault: item.selected_by_default, conflictKind: item.conflict_kind,
      existingSha256: item.existing_sha256,
    })),
    summary: { valid: response.summary.valid, requestedMissing: response.summary.requested_missing,
      otherValid: response.summary.other_valid, invalid: response.summary.invalid,
      alreadyImported: response.summary.already_imported, conflicts: response.summary.conflicts },
  };
}

export const reviewUploadedReturnFiles: typeof LocalApi.reviewUploadedReturnFiles = async (payload) => {
  const clientId = await resolveRemoteCustomer({ gstinFolder: payload.gstinFolder });
  const upload = await authorizeRemoteUpload("return-import", payload.files, clientId, { missing: payload.missing, return_type: payload.returnType ?? "" });
  if (upload.slots.length !== payload.files.length) throw new Error("Upload authorization did not cover all selected files. Review their status before continuing.");
  uploadCustomers.set(upload.upload_id, clientId);
  for (let index = 0; index < upload.slots.length; index += 1) {
    const slot = upload.slots[index];
    try {
      await sendRemoteUploadSlot(upload.upload_id, slot, payload.files[index], clientId);
    } catch (cause) {
      if (!canReconcile(cause)) throw cause;
      // A receive may have completed even when its acknowledgement was lost.
      const current = await getRemoteUpload(upload.upload_id, clientId).catch(() => null);
      const received = current?.slots.find((item) => item.slot_id === slot.slot_id);
      if (!received?.sha256) throw cause;
    }
  }
  return mapReview(await requestJson<ApiReview>(`/api/remote/uploads/${encodeURIComponent(upload.upload_id)}/review${customerQuery(clientId)}`, { method: "POST", body: "{}" }));
};

export const executeReturnImport: typeof LocalApi.executeReturnImport = async (payload) => {
  const clientId = await resolveRemoteCustomer({ gstinFolder: payload.gstinFolder });
  if (uploadCustomers.get(payload.sourceDir) !== clientId) throw new Error("Review these files again before importing them.");
  let status: RemoteUpload;
  try {
    status = await requestJson<RemoteUpload>(`/api/remote/uploads/${encodeURIComponent(payload.sourceDir)}/execute${customerQuery(clientId)}`, {
      method: "POST", body: JSON.stringify({ selected_item_ids: payload.selectedItemIds, conflict_action: payload.conflictAction, save: payload.save ?? true }),
    });
  } catch (cause) {
    if (!canReconcile(cause)) throw cause;
    const reconciled = await getRemoteUpload(payload.sourceDir, clientId).catch(() => null);
    if (!reconciled?.result) throw cause;
    status = reconciled;
  }
  if (!status.result) {
    throw new Error(status.state === "failed" ? "Import failed. Check its status before trying again." : "Import is still running. Check its status before trying again.");
  }
  const result = status.result as ApiResult;
  if (!Number.isInteger(result.imported_files) || !Number.isInteger(result.skipped_files) || typeof result.saved !== "boolean") {
    throw new Error("Import did not return a completed result. Check its status before trying again.");
  }
  for (const inputId of result.input_ids ?? []) rememberProcessingInput(inputId, clientId);
  return {
    importedFiles: result.imported_files, skippedFiles: result.skipped_files,
    importedByLabel: result.imported_by_label ?? {}, messages: result.messages ?? [],
    remainingMissing: result.remaining_missing ?? {}, temporaryPaths: result.input_ids ?? [],
    selectedNames: result.selected_names ?? [], saved: result.saved,
    indexError: result.index_error ?? "", importError: result.import_error ?? "",
  };
};

export const getReturnCoverage: typeof LocalApi.getReturnCoverage = async (payload) => {
  const clientId = await resolveRemoteCustomer({ gstinFolder: payload.gstinFolder });
  const result = await requestJson<{ available_periods: string[]; missing_periods: string[]; unverified_periods?: string[]; available: number; total: number; index_state?: string }>("/api/remote/return-import/coverage", {
    method: "POST", signal: payload.signal,
    body: JSON.stringify({ client_id: clientId, periods: payload.periods, return_type: payload.returnType,
      allow_gstr1_json: payload.allowGstr1Json ?? true, require_sysgen_pdf: payload.requireSysgenPdf ?? false }),
  });
  return { availablePeriods: result.available_periods, missingPeriods: result.missing_periods, unverifiedPeriods: result.unverified_periods, available: result.available, total: result.total, indexState: result.index_state ?? "ready" };
};

export const cleanupUploadedReturnReview: typeof LocalApi.cleanupUploadedReturnReview = async (uploadId) => {
  const clientId = uploadCustomers.get(uploadId);
  if (!clientId) throw new Error("Upload status is unavailable. Review the files again.");
  await cancelRemoteUpload(uploadId, clientId);
  uploadCustomers.delete(uploadId);
};

export const reviewReturnImport: typeof LocalApi.reviewReturnImport = async () => {
  throw new Error("Select the source files on this PC to upload them.");
};
export const reviewReturnPaths: typeof LocalApi.reviewReturnPaths = async () => {
  throw new Error("Select uploaded files or saved application records. Host paths are unavailable remotely.");
};
