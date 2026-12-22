import { requestJson } from "../../api/client";
import { fetchGlobalSettings } from "../../app/settings/api";
import type {
  PortalLoginWorkflow, PortalProfileRequirement, PortalProfileSyncStatus, PortalStatus,
  SessionCreateFromClientRequest, SessionCreateRequest, SessionCreateResponse,
} from "./records";

async function browserPayload(payload: { browserChoice?: "pw" | "chrome" | "edge"; useSystemEdge?: boolean }) {
  if (payload.browserChoice) return { browserChoice: payload.browserChoice, useSystemEdge: Boolean(payload.useSystemEdge) };
  const settings = await fetchGlobalSettings();
  return { browserChoice: settings.browserChoice, useSystemEdge: settings.useSystemEdge };
}

export async function createSession(payload: SessionCreateRequest): Promise<SessionCreateResponse> {
  const browser = await browserPayload(payload);
  const response: any = await requestJson("/session/create", { method: "POST", body: JSON.stringify({
    username: payload.username, password: payload.password, download_dir: payload.downloadDir,
    client_id: payload.clientId, gstin: payload.gstin ?? "", gstin_folder: payload.gstinFolder ?? "",
    browser_choice: browser.browserChoice, use_system_edge: browser.useSystemEdge,
  }) });
  return { sessionId: response.session_id, status: response.status };
}

export async function createSessionFromClient(payload: SessionCreateFromClientRequest): Promise<SessionCreateResponse> {
  const browser = await browserPayload(payload);
  const response: any = await requestJson("/session/create-from-client", { method: "POST", body: JSON.stringify({
    username: payload.username, download_dir: payload.downloadDir, client_id: payload.clientId, gstin: payload.gstin ?? "",
    gstin_folder: payload.gstinFolder ?? "", browser_choice: browser.browserChoice, use_system_edge: browser.useSystemEdge,
  }) });
  return { sessionId: response.session_id, status: response.status };
}

async function workflow(path: string, body: object): Promise<PortalLoginWorkflow> {
  const response: any = await requestJson(path, { method: "POST", body: JSON.stringify(body) });
  const result = { sessionId: response.session_id, workflowState: response.workflow_state, message: response.message };
  if (result.workflowState === "wrong_password") {
    const error = new Error("Invalid Username or Password. Please update the password and try again.") as Error & { workflowState?: string; username?: string };
    error.workflowState = "wrong_password"; error.username = result.message; throw error;
  }
  if (result.workflowState === "error") throw new Error(result.message);
  return result;
}

export const loginSession = (sessionId: string) => workflow("/session/login", { session_id: sessionId });
export const startPortalLogin = (sessionId: string) => workflow("/session/login/start", { session_id: sessionId });
export const continueManualPortalLogin = (sessionId: string) => workflow("/session/login/manual-continue", { session_id: sessionId });
export const retryAutoPortalLogin = (sessionId: string) => workflow("/session/login/retry-auto", { session_id: sessionId });
export const startCdpPortalLogin = (sessionId: string) => workflow("/session/login/cdp-start", { session_id: sessionId });
export const startCdpPortalAdoption = (sessionId: string) => workflow("/session/login/cdp-adopt-start", { session_id: sessionId });
export const submitCdpPortalAdoptionCredentials = (sessionId: string, username: string, password: string) =>
  workflow("/session/login/cdp-adopt-credentials", { session_id: sessionId, username, password });
export const importCdpPortalLogin = (sessionId: string, closeBrowser = false) => workflow("/session/login/cdp-import", { session_id: sessionId, close_browser: closeBrowser });
export const closeCdpPortalLogin = (sessionId: string) => workflow("/session/login/cdp-close", { session_id: sessionId });
export const updatePasswordAndRetry = (sessionId: string, clientId: string, newPassword: string) => workflow("/session/login/update-password", { session_id: sessionId, client_id: clientId, new_password: newPassword });

export async function destroySession(sessionId: string): Promise<void> {
  await requestJson(`/session/${sessionId}`, { method: "DELETE" });
}

export async function getPortalStatus(sessionId: string, recover = false): Promise<PortalStatus> {
  const response: any = await requestJson("/session/portal-status", { method: "POST", body: JSON.stringify({ session_id: sessionId, recover }) });
  return { state: response.state, sessionId: response.session_id, clientId: response.client_id, browserRunning: response.browser_running,
    loggedIn: response.logged_in, message: response.message, workflowState: response.workflow_state,
    workflowMessage: response.workflow_message };
}

export async function focusSession(sessionId: string): Promise<void> {
  await requestJson("/session/focus", { method: "POST", body: JSON.stringify({ session_id: sessionId }) });
}

export async function getPortalProfileRequirement(sessionId: string): Promise<PortalProfileRequirement> {
  const response: any = await requestJson("/session/profile-requirement", { method: "POST", body: JSON.stringify({ session_id: sessionId }) });
  return { sessionId: response.session_id, requirement: response.requirement, message: response.message };
}

export async function startPortalProfileSync(sessionId: string): Promise<PortalProfileSyncStatus> {
  const response: any = await requestJson("/session/profile-sync/start", { method: "POST", body: JSON.stringify({ session_id: sessionId }) });
  return { sessionId: response.session_id, state: response.state, message: response.message, warning: response.warning, error: response.error };
}

export async function getPortalProfileSyncStatus(sessionId: string): Promise<PortalProfileSyncStatus> {
  const response: any = await requestJson("/session/profile-sync/status", { method: "POST", body: JSON.stringify({ session_id: sessionId }) });
  return { sessionId: response.session_id, state: response.state, message: response.message, warning: response.warning, error: response.error };
}
