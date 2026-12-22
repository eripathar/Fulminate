import type * as Desktop from "../features/clients/portalApi";
import { requestJson } from "./client";
import { subscribeApplicationSession } from "./appSession";
import { resolveRemoteCustomer } from "./remoteCustomer";
import type { PortalLoginWorkflow, PortalStatus } from "../features/clients/records";

type Login = { job_id: string; client_id: string; state: string; runtime_attention?: boolean; progress_message?: string; portal_id?: string };
const logins = new Map<string, Login>();
subscribeApplicationSession(() => logins.clear());
export function registerRecoveredLogins(values: Login[]): void {
  for (const login of values) logins.set(login.job_id, login);
}
function registered(id: string): Login {
  const login = logins.get(id);
  if (!login) throw new Error("Start this customer's portal login again.");
  return login;
}
export function remotePortalContext(id: string): { client_id: string; portal_id: string } {
  const login = registered(id);
  if (!login.portal_id) throw new Error("Complete portal login on the runtime machine before continuing.");
  return { client_id: login.client_id, portal_id: login.portal_id };
}
async function action(id: string, operation?: string): Promise<Login> {
  if (!logins.has(id)) {
    const recovered = await requestJson<{ logins: Login[] }>("/api/remote/operations");
    registerRecoveredLogins(recovered.logins);
  }
  const login = registered(id);
  const response = await requestJson<Login>(`/api/remote/portal/login/${encodeURIComponent(login.job_id)}${operation ? `/${operation}` : ""}?client_id=${encodeURIComponent(login.client_id)}`,
    operation ? { method: "POST", body: "{}" } : undefined);
  logins.set(id, response);
  return response;
}
function workflow(login: Login): PortalLoginWorkflow {
  return { sessionId: login.job_id, workflowState: login.runtime_attention || login.state === "needs_user_action" ? "manual_required"
    : login.state === "failed" || login.state === "cancelled" ? "error" : login.state === "completed" ? "logged_in" : "running",
    message: login.progress_message || "Portal login runs on the runtime machine." };
}
export const createSessionFromClient: typeof Desktop.createSessionFromClient = async (payload) => {
  const clientId = await resolveRemoteCustomer({ gstinFolder: payload.gstinFolder, gstin: payload.gstin });
  const recovered = await requestJson<{ logins: Login[] }>("/api/remote/operations");
  registerRecoveredLogins(recovered.logins);
  const existing = recovered.logins.find((item) => item.client_id === clientId && !["failed", "cancelled"].includes(item.state));
  if (existing) return { sessionId: existing.job_id, status: existing.state };
  const response = await requestJson<{ clients: { client_id: string; logins: { login_id: string; portal_type: string; status: string }[] }[] }>("/api/remote/clients");
  const login = response.clients.find((item) => item.client_id === clientId)?.logins.find((item) => item.portal_type === "GST" && item.status === "active");
  if (!login) throw new Error("Select a customer with a saved GST login.");
  const result = await requestJson<Login>("/api/remote/portal/login", { method: "POST", body: JSON.stringify({ client_id: clientId, login_id: login.login_id }) });
  logins.set(result.job_id, result);
  return { sessionId: result.job_id, status: result.state };
};
export const createSession: typeof Desktop.createSession = async () => { throw new Error("Manage saved portal credentials in the desktop app."); };
export const startPortalLogin: typeof Desktop.startPortalLogin = async (id) => workflow(await action(id));
export const loginSession = startPortalLogin;
export const continueManualPortalLogin: typeof Desktop.continueManualPortalLogin = async (id) => workflow(await action(id, "continue"));
export const retryAutoPortalLogin: typeof Desktop.retryAutoPortalLogin = async (id) => workflow(await action(id, "retry"));
export const destroySession: typeof Desktop.destroySession = async (id) => { await action(id, "cancel"); logins.delete(id); };
export const getPortalStatus: typeof Desktop.getPortalStatus = async (id): Promise<PortalStatus> => {
  const login = await action(id);
  let loggedIn = login.state === "completed" && Boolean(login.portal_id);
  if (loggedIn) {
    const status = await requestJson<{ logged_in: boolean; browser_running: boolean }>(`/api/remote/portal/sessions/${encodeURIComponent(login.portal_id! )}/status?client_id=${encodeURIComponent(login.client_id)}`);
    loggedIn = status.logged_in;
  }
  const state = workflow(login);
  return { state: loggedIn ? "logged_in" : "logged_out", sessionId: id, browserRunning: !["failed", "cancelled"].includes(login.state),
    loggedIn, message: state.message, workflowState: state.workflowState, workflowMessage: state.message };
};
export const focusSession: typeof Desktop.focusSession = async () => {};
export const getPortalProfileRequirement: typeof Desktop.getPortalProfileRequirement = async (id) => {
  const context = remotePortalContext(id);
  const response = await requestJson<{ requirement: "ready" | "missing" | "incomplete"; message: string }>(`/api/remote/portal/sessions/${encodeURIComponent(context.portal_id)}/profile-requirement?client_id=${encodeURIComponent(context.client_id)}`);
  return { sessionId: id, ...response };
};
const hostOnly = async (): Promise<never> => { throw new Error("Complete this portal action on the runtime machine, then continue here."); };
async function profileSync(id: string, start: boolean) {
  const context = remotePortalContext(id);
  const response = await requestJson<{ state: string; message: string; warning: string; error: string }>(
    `/api/remote/portal/sessions/${encodeURIComponent(context.portal_id)}/profile-sync?client_id=${encodeURIComponent(context.client_id)}`,
    start ? { method: "POST", body: "{}" } : undefined,
  );
  return { sessionId: id, ...response };
}
export const startPortalProfileSync: typeof Desktop.startPortalProfileSync = (id) => profileSync(id, true);
export const getPortalProfileSyncStatus: typeof Desktop.getPortalProfileSyncStatus = (id) => profileSync(id, false);
export const startCdpPortalLogin = hostOnly;
export const startCdpPortalAdoption: typeof Desktop.startCdpPortalAdoption = hostOnly;
export const submitCdpPortalAdoptionCredentials: typeof Desktop.submitCdpPortalAdoptionCredentials = hostOnly;
export const importCdpPortalLogin = hostOnly;
export const closeCdpPortalLogin = hostOnly;
export const updatePasswordAndRetry = hostOnly;
