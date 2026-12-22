import { applicationSessionHeaders } from "../../api/appSession";
import { requestFormData, requestJson, resolveBaseUrl, sidecarAuthHeaders } from "../../api/client";

export type PdfUtilityDefaults = {
  defaultOutputDir: string;
  maxFiles: number;
  maxFileBytes: number;
  maxBatchBytes: number;
};

export type PdfUtilityResultItem = {
  selectionId: string;
  displayName: string;
  status: "unlocked" | "already_unlocked" | "failed";
  outputPath: string | null;
  errorCode: string;
  message: string;
  browserDownloadToken: string | null;
  browserFileName: string | null;
};

export type PdfUtilityBatchResult = {
  total: number;
  unlocked: number;
  alreadyUnlocked: number;
  failed: number;
  activityId: string;
  openTarget: "file" | "folder" | null;
  folderCount: number;
  results: PdfUtilityResultItem[];
};

type ApiBatchResult = {
  total: number;
  unlocked: number;
  already_unlocked: number;
  failed: number;
  activity_id: string;
  open_target: "file" | "folder" | null;
  folder_count: number;
  results: Array<{
    selection_id: string;
    display_name: string;
    status: "unlocked" | "already_unlocked" | "failed";
    output_path: string | null;
    error_code: string;
    message: string;
    browser_download_token?: string | null;
    browser_file_name?: string | null;
  }>;
};

function mapBatch(response: ApiBatchResult): PdfUtilityBatchResult {
  return {
    total: response.total,
    unlocked: response.unlocked,
    alreadyUnlocked: response.already_unlocked,
    failed: response.failed,
    activityId: response.activity_id,
    openTarget: response.open_target,
    folderCount: response.folder_count,
    results: response.results.map((item) => ({
      selectionId: item.selection_id,
      displayName: item.display_name,
      status: item.status,
      outputPath: item.output_path,
      errorCode: item.error_code,
      message: item.message,
      browserDownloadToken: item.browser_download_token ?? null,
      browserFileName: item.browser_file_name ?? null,
    })),
  };
}

export async function fetchPdfUtilityDefaults(): Promise<PdfUtilityDefaults> {
  const response = await requestJson<{
    default_output_dir: string;
    max_files: number;
    max_file_bytes: number;
    max_batch_bytes: number;
  }>("/api/utilities/pdf-password/defaults");
  return {
    defaultOutputDir: response.default_output_dir,
    maxFiles: response.max_files,
    maxFileBytes: response.max_file_bytes,
    maxBatchBytes: response.max_batch_bytes,
  };
}

export async function removePasswordsFromPaths(payload: {
  items: Array<{ selectionId: string; path: string }>;
  password: string;
  outputDir: string;
  replaceOriginals: boolean;
}): Promise<PdfUtilityBatchResult> {
  const response = await requestJson<ApiBatchResult>("/api/utilities/pdf-password/remove-paths", {
    method: "POST",
    body: JSON.stringify({
      items: payload.items.map((item) => ({
        selection_id: item.selectionId,
        path: item.path,
      })),
      password: payload.password,
      output_dir: payload.outputDir,
      replace_originals: payload.replaceOriginals,
    }),
  });
  return mapBatch(response);
}

export async function removePasswordsFromUploads(payload: {
  items: Array<{ selectionId: string; file: File }>;
  password: string;
  outputDir: string;
  browserDownloads?: boolean;
}): Promise<PdfUtilityBatchResult> {
  const form = new FormData();
  form.append("password", payload.password);
  form.append("output_dir", payload.outputDir);
  if (payload.browserDownloads) form.append("browser_downloads", "true");
  for (const item of payload.items) {
    form.append("selection_ids", item.selectionId);
    form.append("files", item.file, item.file.name);
  }
  return mapBatch(
    await requestFormData<ApiBatchResult>("/api/utilities/pdf-password/remove-uploads", form, {
      method: "POST",
    }),
  );
}

export async function fetchBrowserPdfArtifact(token: string): Promise<Blob> {
  const response = await fetch(`${resolveBaseUrl()}/api/utilities/pdf-password/browser-downloads/${encodeURIComponent(token)}`, {
    headers: { ...sidecarAuthHeaders(), ...applicationSessionHeaders() },
  });
  if (!response.ok) throw new Error("Could not retrieve the unlocked PDF for the selected folder.");
  return response.blob();
}

export async function completeBrowserPdfArtifact(token: string): Promise<void> {
  await requestJson<void>(`/api/utilities/pdf-password/browser-downloads/${encodeURIComponent(token)}/complete`, { method: "POST" });
}
