import { requestJson } from "../../api/client";
import type { ConsoMissingPayload } from "./consoRecords";

export type PdfMergeJob = {
  jobId: string;
  status: "running" | "awaiting_input" | "done" | "error";
  message: string;
  missingPayload: ConsoMissingPayload | null;
  result: {
    outputPath: string;
    message: string;
    folderOpenError: string;
    cancelled?: boolean;
  } | null;
  errors: string[];
};

type PdfMergeJobResponse = {
  job_id: string;
  status: PdfMergeJob["status"];
  message: string;
  missing_payload: ConsoMissingPayload | null;
  result: {
    output_path?: string;
    message?: string;
    folder_open_error?: string;
    cancelled?: boolean;
  } | null;
  errors: string[];
};

function mapJob(response: PdfMergeJobResponse): PdfMergeJob {
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    missingPayload: response.missing_payload ?? null,
    result: response.result
      ? {
          outputPath: response.result.output_path ?? "",
          message: response.result.message ?? "",
          folderOpenError: response.result.folder_open_error ?? "",
          cancelled: Boolean(response.result.cancelled),
        }
      : null,
    errors: response.errors ?? [],
  };
}

export async function startPdfMerge(payload: {
  baseDir: string;
  gstinFolder: string;
  periods: string[];
  returnType: "GSTR1" | "GSTR3B";
  sessionId: string;
}): Promise<PdfMergeJob> {
  const response = await requestJson<PdfMergeJobResponse>("/api/conso-actions/pdf-merge", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      periods: payload.periods,
      return_type: payload.returnType,
      session_id: payload.sessionId,
    }),
  });
  return mapJob(response);
}

export async function getPdfMerge(jobId: string): Promise<PdfMergeJob> {
  return mapJob(await requestJson<PdfMergeJobResponse>(`/api/conso-actions/pdf-merge/${jobId}`));
}

export async function submitPdfMergeAction(
  jobId: string,
  action: string,
  sessionId = "",
): Promise<PdfMergeJob> {
  const response = await requestJson<PdfMergeJobResponse>(`/api/conso-actions/pdf-merge/${jobId}/missing-action`, {
    method: "POST",
    body: JSON.stringify({ action, session_id: sessionId }),
  });
  return mapJob(response);
}
