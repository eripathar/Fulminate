import { checkUploadForm } from "./uploadFileAccess";
import { reportSourceFileWarnings } from "./sourceFileWarnings";
import { scopedRemoteRuntime } from "virtual:fulminate-dev-runtime";
import { ApiError, parseApiError, requireSuccessfulResponse, rejectExpiredApplicationSession } from "./requestTransport";
import { remoteRoute } from "./remoteRoutes";
import { applicationSessionHeaders, captureApplicationSession, checkedApplicationResult } from "./appSession";
import { resolveRemoteCustomer } from "./remoteCustomer";
import { adaptProcessingRequest } from "./remoteProcessingRequests";
import { adaptProcessingUpload } from "./remoteProcessingInputs";
import { adaptWorkflowRequest, adaptWorkflowUpload } from "./remoteWorkflowRequests";
import {
  captureLocalServiceRequestEpoch, configureLocalServiceRecovery,
  recoverLocalService, reportLocalServiceResponse,
} from "./localServiceRecovery";

/** Remote-build replacement for client.ts: no native runtime or local credential. */
export { ApiError } from "./requestTransport";

export function sidecarAuthHeaders(): Record<string, string> { return {}; }
export function resolveBaseUrl(): string { return ""; }
export async function waitForRuntimeBaseUrl(_timeoutMs?: number): Promise<string> { return ""; }
export function buildBackendUnavailableMessage(_baseUrl: string): string {
  return "Backend is unavailable. Please try again shortly.";
}

configureLocalServiceRecovery({
  refreshRuntime: async () => false,
  resolveBaseUrl,
  authHeaders: sidecarAuthHeaders,
});

export async function probeBackendHealth(_baseUrl = "", timeoutMs = 1500): Promise<boolean> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch("/api/remote/health", { cache: "no-store", credentials: "omit", signal: controller.signal });
    return response.ok;
  } catch { return false; }
  finally { window.clearTimeout(timer); }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  // Never permit an adapter caller to turn this into an external request.
  if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\")) {
    throw new Error("A same-origin application route is required.");
  }
  const epoch = captureLocalServiceRequestEpoch();
  const headers = new Headers(init?.headers);
  headers.delete("Authorization");
  for (const [name, value] of Object.entries(applicationSessionHeaders())) headers.set(name, value);
  let response: Response;
  try {
    response = await fetch(remoteRoute(path), { ...init, headers, credentials: "omit", cache: "no-store", redirect: "error" });
  } catch (cause) {
    if (cause instanceof TypeError) {
      await recoverLocalService("unreachable");
      throw new ApiError(buildBackendUnavailableMessage(""), 0);
    }
    throw cause;
  }
  await rejectExpiredApplicationSession(response, headers.get("x-fulminate-user-session") ?? undefined);
  reportLocalServiceResponse(response.status, epoch);
  return requireSuccessfulResponse(response, `Request failed with status ${response.status}.`);
}

export async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const account = captureApplicationSession();
  if (!path.startsWith("/api/remote/")) {
    const adapted = await adaptProcessingRequest(path, init);
    if (adapted !== undefined) return checkedApplicationResult(adapted as T, account);
    const workflow = await adaptWorkflowRequest(path, init);
    if (workflow !== undefined) return checkedApplicationResult(workflow as T, account);
  }
  const parsed = new URL(path, "https://fulminate.invalid");
  if (parsed.pathname === "/api/downloads/matrix") {
    const clientId = await resolveRemoteCustomer({ gstinFolder: parsed.searchParams.get("gstin_folder") || undefined, gstin: parsed.searchParams.get("gstin") || undefined });
    return requestJson<T>("/api/remote/downloads/matrix", { method: "POST", signal: init?.signal, body: JSON.stringify({ client_id: clientId }) });
  }
  if (parsed.pathname === "/api/downloads/sync") {
    const payload = JSON.parse(String(init?.body || "{}")) as { gstin_folder?: string; gstin?: string; rebuild_index?: boolean };
    const clientId = await resolveRemoteCustomer({ gstinFolder: payload.gstin_folder, gstin: payload.gstin });
    return requestJson<T>("/api/remote/downloads/sync", { method: "POST", signal: init?.signal, body: JSON.stringify({ client_id: clientId, rebuild_index: payload.rebuild_index === true }) });
  }
  const headers = new Headers(init?.headers);
  headers.set("Content-Type", "application/json");
  const response = await send(path, { ...init, headers });
  if (response.status === 204) return undefined as T;
  const payload = checkedApplicationResult(await response.json() as T, account);
  if (scopedRemoteRuntime && (parsed.pathname === "/settings/global" || parsed.pathname === "/clients") && payload && typeof payload === "object") {
    Object.assign(payload, { default_download_dir: "remote-inputs" });
  }
  reportSourceFileWarnings(payload);
  return payload;
}

export async function requestBlob(path: string, init?: RequestInit): Promise<Blob> {
  const account = captureApplicationSession();
  const response = await send(path, init);
  return checkedApplicationResult(await response.blob(), account);
}

export async function requestFormData<T>(
  path: string, formData: FormData, init?: Omit<RequestInit, "body" | "headers">,
): Promise<T> {
  const account = captureApplicationSession();
  await checkUploadForm(formData);
  const adapted = await adaptProcessingUpload(path, formData);
  if (adapted !== undefined) return checkedApplicationResult(adapted as T, account);
  const workflow = await adaptWorkflowUpload(path, formData);
  if (workflow !== undefined) return checkedApplicationResult(workflow as T, account);
  const response = await send(path, { ...init, body: formData });
  const payload = checkedApplicationResult(await response.json() as T, account);
  reportSourceFileWarnings(payload);
  return payload;
}
