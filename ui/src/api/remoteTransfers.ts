import { checkUploadFile } from "./uploadFileAccess";
import { requestJson, ApiError } from "./client";
import { isRemoteBrowser } from "./runtimeMode";
import { applicationSessionHeaders, captureApplicationSession, checkedApplicationResult } from "./appSession";
import { rejectExpiredApplicationSession } from "./requestTransport";

const PERMISSION_HEADER = "X-Fulminate-Transfer-Permission";

export type RemoteUploadSlot = {
  slot_id: string;
  filename: string;
  byte_size: number;
  state: string;
  sha256?: string;
};
export type RemoteUpload = {
  upload_id: string;
  state: string;
  slots: RemoteUploadSlot[];
  result?: unknown;
};
type Permission = { permission: string };
type DownloadPermission = Permission & { file: { filename: string; media_type: string; byte_size: number } };

function customerQuery(clientId?: string): string {
  return clientId ? `?client_id=${encodeURIComponent(clientId)}` : "";
}

function requireRemote(): void {
  if (!isRemoteBrowser()) throw new Error("Remote transfer requires the remote browser build.");
}

async function transfer(path: string, permission: string, account: number, init?: RequestInit): Promise<Response> {
  requireRemote();
  checkedApplicationResult(undefined, account);
  const sessionHeaders = applicationSessionHeaders();
  const response = await fetch(path, {
    ...init, credentials: "omit", redirect: "error", cache: "no-store",
    headers: { ...sessionHeaders, [PERMISSION_HEADER]: permission },
  });
  try {
    await rejectExpiredApplicationSession(response, sessionHeaders["x-fulminate-user-session"]);
  } catch (error) {
    // An expired session is intentionally cleared by the helper; only replace
    // the error if a different account was installed while it parsed the body.
    if (applicationSessionHeaders()["x-fulminate-user-session"]) checkedApplicationResult(undefined, account);
    throw error;
  }
  checkedApplicationResult(undefined, account);
  if (!response.ok) {
    throw new ApiError("File transfer failed. Refresh its status before trying again.", response.status);
  }
  return response;
}

export async function authorizeRemoteUpload(
  workflow: string, files: readonly File[], clientId?: string,
  businessArgs: { missing?: Record<string, unknown>; return_type?: string } = {},
): Promise<RemoteUpload> {
  requireRemote();
  return requestJson<RemoteUpload>("/api/remote/uploads", {
    method: "POST",
    body: JSON.stringify({ workflow, ...businessArgs, ...(clientId ? { client_id: clientId } : {}),
      files: files.map((file) => ({ filename: file.name, byte_size: file.size })) }),
  });
}

export async function getRemoteUpload(uploadId: string, clientId?: string): Promise<RemoteUpload> {
  requireRemote();
  return requestJson(`/api/remote/uploads/${encodeURIComponent(uploadId)}${customerQuery(clientId)}`);
}

export async function cancelRemoteUpload(uploadId: string, clientId?: string): Promise<void> {
  requireRemote();
  await requestJson(`/api/remote/uploads/${encodeURIComponent(uploadId)}${customerQuery(clientId)}`, { method: "DELETE" });
}

/** On a disconnected acknowledgement, callers reconcile by upload ID before retrying. */
export async function sendRemoteUploadSlot(
  uploadId: string, slot: RemoteUploadSlot, file: File, clientId?: string, signal?: AbortSignal,
): Promise<RemoteUpload> {
  requireRemote();
  const account = captureApplicationSession();
  if (file.name !== slot.filename || file.size !== slot.byte_size) {
    throw new Error("The selected file differs from the authorized upload.");
  }
  const { permission } = await requestJson<Permission>(
    `/api/remote/uploads/${encodeURIComponent(uploadId)}/files/${encodeURIComponent(slot.slot_id)}/permission${customerQuery(clientId)}`,
    { method: "POST", body: "{}", signal },
  );
  await checkUploadFile(file);
  const response = await transfer(`/api/remote/transfer/upload${customerQuery(clientId)}`, permission, account, { method: "POST", body: file, signal });
  return checkedApplicationResult(await response.json() as RemoteUpload, account);
}

export async function downloadRemoteFile(
  fileId: string, context: { client_id?: string; revision?: number } = {}, signal?: AbortSignal,
): Promise<void> {
  requireRemote();
  const account = captureApplicationSession();
  const descriptor = await requestJson<DownloadPermission>(
    `/api/remote/files/${encodeURIComponent(fileId)}/download-permission`,
    { method: "POST", body: JSON.stringify(context), signal },
  );
  const response = await transfer(`/api/remote/transfer/download${customerQuery(context.client_id)}`, descriptor.permission, account, { signal });
  const blob = await response.blob();
  checkedApplicationResult(undefined, account);
  if (blob.size !== descriptor.file.byte_size) throw new Error("The download was incomplete. Please try again.");
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  try {
    link.href = objectUrl;
    link.download = descriptor.file.filename;
    link.hidden = true;
    document.body.appendChild(link);
    link.click();
  } finally {
    link.remove();
    // Give the browser the next task to begin consuming the Blob before disposing it.
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
  }
}
