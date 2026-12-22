import { ApiError, requestJson } from "./client";
import { resolveRemoteCustomer } from "./remoteCustomer";
import { processingCustomer, processingInputWorkflow, rememberProcessingCustomer, registerProcessingResponse, requireProcessingInput } from "./remoteProcessingInputs";
import { projectRemoteOutputs } from "./remoteOutputPaths";
import { withRemoteInvocation } from "./remoteInvocation";
import { remotePortalContext, registerRecoveredLogins } from "./remotePortalApi";

const jobs = new Map<string, string>();
export async function recoverRemoteOperations(): Promise<void> {
  const response = await requestJson<{ jobs: { job_id: string; client_id: string }[]; logins: Parameters<typeof registerRecoveredLogins>[0] }>("/api/remote/operations");
  for (const job of response.jobs) jobs.set(job.job_id, job.client_id);
  registerRecoveredLogins(response.logins);
}
const nativeFields = new Set(["base_dir", "gstin_folder", "input_origin", "session_id", "purchase_register_xlsx", "annual_8a_xlsx", "annual_8a_paths", "anchor_path", "satellite_1_path",
  ...["gstr1", "gstr1_pdf", "gstr2b", "gstr3b", "ewb", "einv"].map((source) => `${source}_paths`)]);
function pick(body: Record<string, unknown>, names: string[]): Record<string, unknown> {
  return Object.fromEntries(names.filter((key) => key in body).map((key) => [key, body[key]]));
}
async function customer(body: Record<string, unknown>, query: URLSearchParams): Promise<string> {
  const folder = String(body.gstin_folder || query.get("gstin_folder") || "");
  if (folder) return resolveRemoteCustomer({ gstinFolder: folder });
  return processingCustomer(String(body.reco_kind || query.get("reco_kind") || ""), typeof body.path === "string" ? body.path : undefined);
}
async function result(path: string, body: Record<string, unknown> | undefined, clientId: string, init?: RequestInit, workflow?: string): Promise<unknown> {
  const payload = body ? { client_id: clientId, ...body } : undefined;
  const response = await withRemoteInvocation(path, payload, (headers) => requestJson<Record<string, unknown>>(path, { ...init, headers: { ...init?.headers, ...headers }, ...(payload ? { method: "POST", body: JSON.stringify(payload) } : {}) }));
  if (typeof response.job_id === "string") jobs.set(response.job_id, clientId);
  registerProcessingResponse(response, clientId, workflow);
  return projectRemoteOutputs(response, clientId);
}
export async function adaptProcessingRequest(path: string, init?: RequestInit): Promise<unknown> {
  const url = new URL(path, "https://fulminate.invalid");
  const body = JSON.parse(String(init?.body || "{}")) as Record<string, unknown>;
  const job = url.pathname.match(/^\/api\/(reco|conso)\/(job|stop)\/([^/]+)$/);
  if (job) {
    if (!jobs.has(decodeURIComponent(job[3]))) await recoverRemoteOperations();
    const clientId = jobs.get(decodeURIComponent(job[3]));
    if (!clientId) throw new ApiError("Reload this job from its workflow before continuing.", 404);
    return result(`/api/remote/${job[1]}/${job[2]}/${job[3]}?client_id=${encodeURIComponent(clientId)}`, job[2] === "stop" ? {} : undefined, clientId, init);
  }
  const review = url.pathname.match(/^\/api\/reco\/review\/([^/]+)\/(?:phase\/[^/]+|group\/[^/]+\/members)$/);
  const missing = url.pathname.match(/^\/api\/conso\/job\/([^/]+)\/missing-action$/);
  if (review || missing) {
    if (!jobs.has(decodeURIComponent((review || missing)![1]))) await recoverRemoteOperations();
    const clientId = jobs.get(decodeURIComponent((review || missing)![1]));
    if (!clientId) throw new Error("Reload this job from its workflow before continuing.");
    if (missing) {
      const payload: Record<string, unknown> = { action: body.action };
      if (body.session_id) {
        const portal = remotePortalContext(String(body.session_id));
        if (portal.client_id !== clientId) throw new Error("Select this customer's portal session.");
        payload.portal_id = portal.portal_id;
      }
      return result(`/api/remote${url.pathname.slice(4)}`, payload, clientId, init);
    }
    const query = new URLSearchParams({ client_id: clientId });
    for (const key of ["scope", "start", "limit"]) {
      const value = url.searchParams.get(key);
      if (value !== null) query.set(key, value);
    }
    return result(`/api/remote${url.pathname.slice(4)}?${query}`, undefined, clientId, init);
  }
  if (!url.pathname.startsWith("/api/reco/") && !url.pathname.startsWith("/api/conso/")) return undefined;
  const admitted = ["/api/reco/setup", "/api/reco/save-settings", "/api/reco/template", "/api/reco/purchase-template", "/api/reco/tally-import",
    "/api/reco/purchase-import/inspect", "/api/reco/prepare-job", "/api/reco/run-job", "/api/reco/outward/setup", "/api/reco/outward/ewb-template", "/api/reco/outward/select-existing", "/api/reco/input/select-existing", "/api/reco/select-existing-input", "/api/conso/run-job"];
  if (!admitted.includes(url.pathname)) return undefined;
  const clientId = await customer(body, url.searchParams);
  const workflow = String(body.reco_kind || url.searchParams.get("reco_kind") || (url.pathname.includes("outward") ? "outward_vs_ewb_einv" : "purchase_vs_2b"));
  rememberProcessingCustomer(workflow, clientId);
  if (url.pathname.endsWith("/setup")) {
    const query = new URLSearchParams({ client_id: clientId });
    if (url.pathname.includes("outward")) query.set("fy", url.searchParams.get("fy") || ""); else query.set("reco_kind", workflow);
    return result(`/api/remote${url.pathname.slice(4)}?${query}`, undefined, clientId, init, workflow);
  }
  if (url.pathname.endsWith("/save-settings")) return result("/api/remote/reco/save-settings", pick(body, ["reco_kind", "effective_settings", "advanced_open"]), clientId, init);
  if (url.pathname === "/api/reco/outward/ewb-template") return result("/api/remote/reco/outward/ewb-template", {}, clientId, init, workflow);
  if (url.pathname === "/api/reco/outward/select-existing") return result("/api/remote/reco/outward/select-existing", {
    input_id: requireProcessingInput(body.path, clientId), ...pick(body, ["kind", "existing_hashes", "expected_gstin"]),
  }, clientId, init);
  if (url.pathname === "/api/reco/input/select-existing" || url.pathname === "/api/reco/select-existing-input") return result("/api/remote/reco/input/select-existing", {
    input_id: requireProcessingInput(body.path, clientId), workflow: processingInputWorkflow(String(body.path)),
  }, clientId, init, processingInputWorkflow(String(body.path)));
  if (url.pathname.endsWith("template")) return result("/api/remote/reco/template", { reco_kind: workflow, ...pick(body, ["template_name"]) }, clientId, init, workflow);
  if (url.pathname.endsWith("/tally-import")) return result("/api/remote/reco/tally-import", { b2b_input_id: requireProcessingInput(body.b2b_path, clientId), cdn_input_id: body.cdn_path ? requireProcessingInput(body.cdn_path, clientId) : null,
    ...pick(body, ["b2b_sheet", "cdn_sheet", "ignore_reverse_charge"]) }, clientId, init);
  if (url.pathname.endsWith("/inspect")) return result("/api/remote/reco/purchase-import/inspect", { input_id: requireProcessingInput(body.path, clientId), ...pick(body, ["header_row", "column_mapping", "sheet_name"]) }, clientId, init);
  // Business fields retain the common backend request contract; this adapter only removes native resources.
  const payload = Object.fromEntries(Object.entries(body).filter(([key]) => !nativeFields.has(key)));
  if (Array.isArray(body.annual_8a_paths)) payload.annual_8a_input_ids = body.annual_8a_paths.map((id) => requireProcessingInput(id, clientId));
  for (const source of ["gstr1", "gstr1_pdf", "gstr2b", "gstr3b", "ewb", "einv"]) {
    if (Array.isArray(body[`${source}_paths`])) payload[`${source}_input_ids`] = (body[`${source}_paths`] as unknown[]).map((id) => requireProcessingInput(id, clientId));
  }
  for (const [from, to] of [["purchase_register_xlsx", "purchase_input_id"], ["annual_8a_xlsx", "purchase_input_id"], ["anchor_path", "anchor_input_id"], ["satellite_1_path", "satellite_1_input_id"]]) {
    if (body[from]) payload[to] = requireProcessingInput(body[from], clientId);
  }
  return result(`/api/remote${url.pathname.slice(4)}`, payload, clientId, init);
}
