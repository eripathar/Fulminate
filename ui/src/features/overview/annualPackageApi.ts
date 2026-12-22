import type { WorkflowProgress } from "../../shared/workflowProgress";
import { requestFormData, requestJson } from "../../api/client";
import type { ConsoInputPrompt, ConsoMissingPayload } from "./consoRecords";

export type PackageOutput = { key: string; group: string; family: string; label: string; periods?: string[] };
export type PackagePartFile = { id: string; name: string; size: number; modified_ns: number };
export type PackagePrompt = { id: string; kind: string; message?: string; available_actions: string[]; missing_pdfs?: string[]; files?: PackagePartFile[]; missing_payload?: ConsoMissingPayload; input_prompt?: ConsoInputPrompt };
export type PackageJob = { progress?: WorkflowProgress; job_id: string; status: string; message: string; messages: string[]; has_files: boolean; prompt: PackagePrompt | null; rows: { key: string; label: string; status: string; message: string; files: string[]; notes: string[] }[] };
export type PackageSelection = { client_id: string; outputs: string[]; conso_validation: Record<string, boolean> };
const root = "/api/annual-package";
export const fetchPackageCatalog = (signal?: AbortSignal) => requestJson<{ fy: string; outputs: PackageOutput[] }>(`${root}/catalog`, { signal });
export const fetchClientPackage = (clientId: string, signal?: AbortSignal) => requestJson<{ job: PackageJob | null }>(`${root}/active/${encodeURIComponent(clientId)}`, { signal });
export const preparePackage = (selection: PackageSelection) => requestJson(`${root}/prepare`, { method: "POST", body: JSON.stringify(selection) });
export const startPackage = (selection: PackageSelection, requestId: string) => requestJson<PackageJob>(`${root}/start`, { method: "POST", body: JSON.stringify({ ...selection, request_id: requestId }) });
export const answerPackage = (id: string, promptId: string, action: string, sessionId = "", selectedParts: string[] = []) => requestJson<PackageJob>(`${root}/jobs/${id}/action`, { method: "POST", body: JSON.stringify({ prompt_id: promptId, action, session_id: sessionId, ...(selectedParts.length ? { selected_parts: selectedParts } : {}) }) });
export const retryPackage = (id: string) => requestJson<PackageJob>(`${root}/jobs/${id}/retry`, { method: "POST" });
export const stopPackage = (id: string) => requestJson<PackageJob>(`${root}/jobs/${id}/stop`, { method: "POST" });
export const openPackageFolder = (id: string) => requestJson(`${root}/jobs/${id}/open-folder`, { method: "POST" });
export const uploadGstr9Pdf = (id: string, promptId: string, kind: string, file: File) => {
  const data = new FormData();
  data.set("prompt_id", promptId); data.set("kind", kind); data.set("file", file);
  return requestFormData<{ accepted: boolean }>(`${root}/jobs/${id}/gstr9-pdf`, data, { method: "POST" });
};
