import { activityView } from "../../shared/workflowProgress";
import type { RecoJobStatus, RecoRunResult } from "./records";

export type RecoCompletion = {
  result: RecoRunResult;
  logLines: string[];
  dismissed: boolean;
  jobId?: string;
};

export function makeRecoCompletion(status: RecoJobStatus, result: RecoRunResult): RecoCompletion {
  const progress = status.progress?.activities.length ? status.progress : null;
  const activity = activityView(progress, status.messages ?? [], status.lastMessage || status.message || result.message);
  return {
    result,
    logLines: result.status === "success" ? activity.rows.flatMap(row => row.rawMessages) : [],
    dismissed: false,
    jobId: status.jobId,
  };
}
