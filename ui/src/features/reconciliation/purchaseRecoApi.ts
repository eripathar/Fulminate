import { requestFormData, requestJson } from "../../api/client";
import {
  getBooksRecoJob as getPurchaseRecoJob,
  getDownloadJob,
  openRecoPath,
  startBooksPrepareJob as startPurchaseRecoPrepareJob,
  startBooksRecoJob as startPurchaseRecoJob,
  startMissingPortalDownload as startMissing2BDownload,
  stopRecoJob,
} from "./booksRecoApi";
import type {
  TallyImportResult,
  UploadedInputFile,
} from "./purchaseRecoRecords";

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

export { getDownloadJob, getPurchaseRecoJob, openRecoPath, startMissing2BDownload, startPurchaseRecoJob, startPurchaseRecoPrepareJob, stopRecoJob };

export async function uploadPurchaseRecoInput(payload: {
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
  const response = await requestFormData<UploadedInputApiResponse>("/api/reco/upload-input", formData, { method: "POST" });
  return {
    storedPath: response.stored_path,
    fileName: response.file_name,
    sheetNames: response.sheet_names,
  };
}

export async function createPurchaseRecoTemplate(payload: {
  baseDir: string;
  gstinFolder: string;
}): Promise<UploadedInputFile> {
  const response = await requestJson<UploadedInputApiResponse>("/api/reco/purchase-template", {
    method: "POST",
    body: JSON.stringify({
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

export async function selectExistingPurchaseRecoInput(payload: {
  baseDir: string;
  gstinFolder: string;
  path: string;
}): Promise<UploadedInputFile> {
  const response = await requestJson<UploadedInputApiResponse>("/api/reco/select-existing-input", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      path: payload.path,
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
