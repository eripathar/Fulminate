import { requestJson } from "../../api/client";
import type { RecoJobStatus, RecoRunRequest, RecoRunResult } from "./records";
import { buildRecoRunRequestBody } from "./recoRunRequestBody";
export { buildRecoRunRequestBody } from "./recoRunRequestBody";

export async function continueRecoReview(jobId: string, reviewState: Record<string, unknown>, allowMissingPeriods = false, reprepare = false): Promise<string> {
  const response = await requestJson<{ job_id: string }>(`/api/reco/review/continue/${encodeURIComponent(jobId)}`, {
    method: "POST", body: JSON.stringify({ review_state: reviewState, allow_missing_periods: allowMissingPeriods, reprepare }),
  });
  return response.job_id;
}

type RecoRunApiResponse = {
  status: string;
  message: string;
  errors?: string[];
  warnings?: string[];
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
  progress?: import("../../shared/workflowProgress").WorkflowProgress | null;
  job_id: string;
  status: string;
  message: string;
  last_message: string;
  messages?: string[];
  errors?: string[];
  warnings?: string[];
  data?: RecoRunApiResponse;
};

function mapRecoResult(response: RecoRunApiResponse): RecoRunResult {
  return {
    status: response.status,
    message: response.message,
    errors: response.errors ?? [],
    warnings: response.warnings ?? [],
    data: response.data
        ? {
          recoKind: response.data.reco_kind,
          outputPath: response.data.output_path ?? null,
          sheetNames: response.data.sheet_names ?? [],
          periods: response.data.periods ?? [],
          summary: response.data.summary ?? {},
          details: response.data.details ?? {},
          reviewState: response.data.review_state ?? {},
        }
      : undefined,
  };
}

export async function startRecoJob(request: RecoRunRequest): Promise<RecoJobStatus> {
  const response = await requestJson<RecoJobApiResponse>("/api/reco/run-job", {
    method: "POST",
    body: JSON.stringify(buildRecoRunRequestBody(request)),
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

export async function getRecoJob(jobId: string): Promise<RecoJobStatus> {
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

export { openOutputPath as openRecoPath } from "../../shared/openOutputPath";
