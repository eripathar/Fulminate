import { requestJson } from "../../api/client";
import { getBooksRecoJob, selectExistingBooksRecoInput, uploadBooksRecoInput } from "./booksRecoApi";
import type { UploadedInputFile } from "./purchaseRecoRecords";
import type { RecoJobStatus } from "./records";
import type { RecoSettingsMap } from "./recoSettingsRecords";

type UploadedInputApiResponse = {
  stored_path: string;
  file_name: string;
  sheet_names: string[];
};

export async function createRandomRecoTemplate(payload: {
  baseDir: string;
  gstinFolder: string;
  templateName: string;
}): Promise<UploadedInputFile> {
  const response = await requestJson<UploadedInputApiResponse>("/api/reco/template", {
    method: "POST",
    body: JSON.stringify({
      reco_kind: "random_reco",
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      template_name: payload.templateName,
    }),
  });
  return {
    storedPath: response.stored_path,
    fileName: response.file_name,
    sheetNames: response.sheet_names,
  };
}

export async function uploadRandomRecoInput(payload: {
  baseDir: string;
  gstinFolder: string;
  file: File;
}): Promise<UploadedInputFile> {
  return uploadBooksRecoInput({
    baseDir: payload.baseDir,
    gstinFolder: payload.gstinFolder,
    kind: "random_reco_input",
    file: payload.file,
  });
}

export async function selectExistingRandomRecoInput(payload: {
  baseDir: string;
  gstinFolder: string;
  path: string;
}): Promise<UploadedInputFile> {
  return selectExistingBooksRecoInput(payload);
}

export async function startRandomRecoJob(payload: {
  baseDir: string;
  gstinFolder: string;
  anchorPath: string;
  satellite1Path: string;
  anchorLabel: string;
  satellite1Label: string;
  algoConfig: RecoSettingsMap;
  reviewState?: Record<string, unknown>;
}): Promise<RecoJobStatus> {
  const response = await requestJson<{
    job_id: string;
    status: string;
    message: string;
    last_message: string;
    messages?: string[];
    progress?: import("../../shared/workflowProgress").WorkflowProgress | null;
    errors?: string[];
    warnings?: string[];
  }>("/api/reco/run-job", {
    method: "POST",
    body: JSON.stringify({
      reco_kind: "random_reco",
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      anchor_path: payload.anchorPath,
      satellite_1_path: payload.satellite1Path,
      anchor_label: payload.anchorLabel,
      satellite_1_label: payload.satellite1Label,
      algo_config: payload.algoConfig,
      review_state: payload.reviewState ?? {},
    }),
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
  };
}

export async function getRandomRecoJob(jobId: string): Promise<RecoJobStatus> {
  return getBooksRecoJob(jobId);
}
