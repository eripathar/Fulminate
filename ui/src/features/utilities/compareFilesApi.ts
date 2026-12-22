import { requestFormData, requestJson } from "../../api/client";

export type CompareAlgorithm = "sha256" | "sha512" | "sha1" | "md5";

export type CompareJobResult = {
  file1_hash: string;
  file2_hash: string;
  compare_file1_hash: string;
  compare_file2_hash: string;
  compare_algorithm: CompareAlgorithm;
  display_algorithm: CompareAlgorithm;
  equal: boolean;
  same_file: boolean;
  hashes: Record<CompareAlgorithm, { file1: string; file2: string }>;
};

export type CompareJob = {
  job_id: string;
  status: "queued" | "running" | "cancelling" | "cancelled" | "succeeded" | "failed";
  percent: number;
  bytes_processed: number;
  total_bytes: number;
  result: CompareJobResult | null;
  error: string;
};

export async function startPathCompare(payload: { file1Path: string; file2Path: string; compareAlgorithm: CompareAlgorithm; displayAlgorithm: CompareAlgorithm }): Promise<CompareJob> {
  return requestJson<CompareJob>("/api/utilities/compare-files/jobs/path", {
    method: "POST",
    body: JSON.stringify({ file1_path: payload.file1Path, file2_path: payload.file2Path, compare_algorithm: payload.compareAlgorithm, display_algorithm: payload.displayAlgorithm }),
  });
}

export async function startUploadCompare(payload: { files: [File, File]; compareAlgorithm: CompareAlgorithm; displayAlgorithm: CompareAlgorithm }): Promise<CompareJob> {
  const form = new FormData();
  form.append("compare_algorithm", payload.compareAlgorithm);
  form.append("display_algorithm", payload.displayAlgorithm);
  form.append("files", payload.files[0], payload.files[0].name);
  form.append("files", payload.files[1], payload.files[1].name);
  return requestFormData<CompareJob>("/api/utilities/compare-files/jobs/upload", form, { method: "POST" });
}

export function getCompareJob(jobId: string): Promise<CompareJob> {
  return requestJson<CompareJob>(`/api/utilities/compare-files/jobs/${encodeURIComponent(jobId)}`);
}

export function cancelCompareJob(jobId: string): Promise<CompareJob> {
  return requestJson<CompareJob>(`/api/utilities/compare-files/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
}
