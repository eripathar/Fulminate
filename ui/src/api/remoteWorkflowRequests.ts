import { requestJson } from "./client";
import { resolveRemoteCustomer } from "./remoteCustomer";
import { remotePortalContext } from "./remotePortalApi";
import { projectRemoteOutputs, registerRemoteOutput } from "./remoteOutputPaths";
import { authorizeRemoteUpload, getRemoteUpload, sendRemoteUploadSlot } from "./remoteTransfers";
import { ambiguousTransferFailure, recoverRemoteCommit } from "./remoteTransferRecovery";

const jobs = new Map<string, string>();
function pick(body: Record<string, unknown>, fields: string[]): Record<string, unknown> {
  return Object.fromEntries(fields.filter((key) => key in body).map((key) => [key, body[key]]));
}
async function receive(path: string, clientId: string, body?: object, init?: RequestInit): Promise<unknown> {
  const response = await requestJson<Record<string, unknown>>(path, { ...init, ...(body ? { method: "POST", body: JSON.stringify(body) } : {}) });
  if (typeof response.job_id === "string") jobs.set(response.job_id, clientId);
  return projectRemoteOutputs(response, clientId);
}
export async function adaptWorkflowRequest(path: string, init?: RequestInit): Promise<unknown> {
  const url = new URL(path, "https://fulminate.invalid");
  const body = JSON.parse(String(init?.body || "{}")) as Record<string, unknown>;
  if (url.pathname === "/download/start") {
    const context = remotePortalContext(String(body.session_id));
    const selection = Array.isArray(body.selected_items) ? body.selected_items as Record<string, unknown>[] : [];
    return receive("/api/remote/portal/downloads", context.client_id, { ...context,
      ...pick(body, ["periods", "browser_downloads", "api_return_types", "conflict_action", "background_mode", "gstr1_browser_generation", "review_gstr3b_filing"]),
      selected_items: selection.map((item) => pick(item, ["period", "column_key", "state"])) }, init);
  }
  const download = url.pathname.match(/^\/download\/(status|stop|filing-decision)\/([^/]+)$/);
  const ledger = url.pathname.match(/^\/api\/ledgers\/export\/([^/]+)$/);
  if (download || ledger) {
    const id = decodeURIComponent(download ? download[2] : ledger![1]);
    const clientId = jobs.get(id);
    if (!clientId) throw new Error("Reload this job through its workflow before continuing.");
    const action = download?.[1];
    const route = download ? `/api/remote/portal/downloads/${encodeURIComponent(id)}${action === "status" ? "" : `/${action}`}` : `/api/remote/portal/ledgers/export/${encodeURIComponent(id)}`;
    return receive(`${route}?client_id=${encodeURIComponent(clientId)}`, clientId,
      action === "filing-decision" ? pick(body, ["decision_id", "choice"]) : action === "stop" ? {} : undefined, init);
  }
  if (url.pathname === "/api/ledgers/export") {
    const clientId = await resolveRemoteCustomer({ gstinFolder: String(body.gstin_folder) });
    return receive("/api/remote/portal/ledgers/export", clientId, { client_id: clientId,
      ...pick(body, ["ledger_kind", "periods", "hide_full_zero_columns", "hide_total_columns", "colorful"]) }, init);
  }
  if (url.pathname === "/api/utilities/pdf-password/defaults") return requestJson("/api/remote/utilities/pdf-password/defaults");
  return undefined;
}
export async function adaptWorkflowUpload(path: string, form: FormData): Promise<unknown> {
  if (path !== "/api/utilities/pdf-password/remove-uploads") return undefined;
  const files = form.getAll("files").filter((file): file is File => file instanceof File);
  const upload = await authorizeRemoteUpload("pdf-password", files);
  if (upload.slots.length !== files.length) throw new Error("Upload authorization did not cover the selected files.");
  for (let index = 0; index < files.length; index += 1) {
    const slot = upload.slots[index];
    try { await sendRemoteUploadSlot(upload.upload_id, slot, files[index]); }
    catch (cause) {
      if (!ambiguousTransferFailure(cause)) throw cause;
      const status = await getRemoteUpload(upload.upload_id).catch(() => null);
      if (!status?.slots.find((item) => item.slot_id === slot.slot_id)?.sha256) throw cause;
    }
  }
  const status = await recoverRemoteCommit(upload.upload_id, undefined, () => requestJson(`/api/remote/uploads/${encodeURIComponent(upload.upload_id)}/pdf-password/execute`, {
    method: "POST", body: JSON.stringify({ password: String(form.get("password") || "") }),
  }));
  if (!status.result) throw new Error("PDF processing is still running. Refresh its status before retrying.");
  const ids = form.getAll("selection_ids").map(String);
  const result = status.result as Record<string, unknown>;
  const items = Array.isArray(result.results) ? result.results as Record<string, unknown>[] : [];
  return { ...result, default_output_dir: "", activity_id: result.activity_id || "", results: items.map((item) => {
    const index = upload.slots.findIndex((slot) => slot.slot_id === item.selection_id);
    return { ...item, selection_id: ids[index] || item.selection_id,
      output_path: item.output ? registerRemoteOutput(item.output as Parameters<typeof registerRemoteOutput>[0]) : null,
      browser_download_token: null };
  }) };
}
