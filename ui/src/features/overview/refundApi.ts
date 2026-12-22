import { requestJson } from "../../api/client";
import type { RefundWorkbookJobStatus, RefundWorkbookRequest } from "./refundRecords";

type RefundWorkbookJobApiResponse = {
  job_id: string;
  status: RefundWorkbookJobStatus["status"];
  message: string;
  last_message: string;
  messages?: string[];
  output_path?: string | null;
  errors?: string[];
};

function mapJob(response: RefundWorkbookJobApiResponse): RefundWorkbookJobStatus {
  return {
    jobId: response.job_id,
    status: response.status,
    message: response.message,
    lastMessage: response.last_message,
    messages: response.messages ?? [],
    outputPath: response.output_path ?? "",
    errors: response.errors ?? [],
  };
}

export async function startRefundWorkbookJob(payload: RefundWorkbookRequest): Promise<RefundWorkbookJobStatus> {
  const response = await requestJson<RefundWorkbookJobApiResponse>("/api/refund/workbook", {
    method: "POST",
    body: JSON.stringify({
      base_dir: payload.baseDir,
      gstin_folder: payload.gstinFolder,
      gstin: payload.gstin,
      fy: payload.fy,
      periods: payload.periods,
      higher_rate: payload.higherRate,
      lower_rate: payload.lowerRate,
    }),
  });
  return mapJob(response);
}

export async function getRefundWorkbookJob(jobId: string): Promise<RefundWorkbookJobStatus> {
  const response = await requestJson<RefundWorkbookJobApiResponse>(`/api/refund/workbook/${jobId}`);
  return mapJob(response);
}
