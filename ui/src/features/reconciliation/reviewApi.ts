import { requestJson } from "../../api/client";
import { invoke } from "@tauri-apps/api/core";

export type ReviewPage<T> = {
  phase_id: string;
  scope: string;
  start: number;
  limit: number;
  total: number;
  rows: Array<T & { position: number; row_key: string }>;
};

export type ReviewMemberPage<T> = {
  scope: string;
  member_ref: string;
  start: number;
  limit: number;
  total: number;
  rows: Array<T & { position: number }>;
};

const RETRY_DELAYS = [120, 300];

async function withRetry<T>(request: () => Promise<T>): Promise<T> {
  let lastError: unknown;
  for (let attempt = 0; attempt <= RETRY_DELAYS.length; attempt += 1) {
    try {
      return await request();
    } catch (error) {
      lastError = error;
      if (attempt < RETRY_DELAYS.length) {
        await new Promise((resolve) => window.setTimeout(resolve, RETRY_DELAYS[attempt]));
      }
    }
  }
  throw lastError instanceof Error ? lastError : new Error("Could not load review rows.");
}

export function getReviewPage<T>(options: {
  sessionId: string;
  phaseId: string;
  scope: string;
  start: number;
  limit?: number;
}): Promise<ReviewPage<T>> {
  if (import.meta.env.MODE === "reco") {
    return invoke("reco_request", { payload: {
      operation: "phase", session_id: options.sessionId, phase_id: options.phaseId,
      scope: options.scope, start: options.start, limit: options.limit ?? 200,
    } });
  }
  const query = new URLSearchParams({
    scope: options.scope,
    start: String(options.start),
    limit: String(options.limit ?? 200),
  });
  return withRetry(() => requestJson<ReviewPage<T>>(
    `/api/reco/review/${encodeURIComponent(options.sessionId)}/phase/${encodeURIComponent(options.phaseId)}?${query}`,
  ));
}

export function getReviewMembers<T>(options: {
  sessionId: string;
  memberRef: string;
  scope: string;
  start: number;
  limit?: number;
}): Promise<ReviewMemberPage<T>> {
  if (import.meta.env.MODE === "reco") {
    return invoke("reco_request", { payload: {
      operation: "members", session_id: options.sessionId, member_ref: options.memberRef,
      scope: options.scope, start: options.start, limit: options.limit ?? 200,
    } });
  }
  const query = new URLSearchParams({
    scope: options.scope,
    start: String(options.start),
    limit: String(options.limit ?? 200),
  });
  return withRetry(() => requestJson<ReviewMemberPage<T>>(
    `/api/reco/review/${encodeURIComponent(options.sessionId)}/group/${encodeURIComponent(options.memberRef)}/members?${query}`,
  ));
}
