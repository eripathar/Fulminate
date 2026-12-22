import type { PortalProfileRequirement, PortalStatus, SelectedClient } from "../../features/clients/records";

export const PORTAL_STATUS_POLL_MS = 30000;
export const PORTAL_STATUS_POLL_WINDOW_MS = 5 * 60 * 1000;

export type UsePortalStatusArgs = {
  selectedClient: SelectedClient | null;
  defaultDownloadDir: string;
  onSessionUpdate: (payload: {
    sessionId?: string | null;
    connectionLabel?: string;
    gstin?: string;
    gstinFolder?: string;
  }, expectedClientId?: string) => void;
};

export type PortalWorkflowModalState =
  | { kind: "none" }
  | { kind: "login_connecting"; sessionId: string }
  | { kind: "login_waiting"; sessionId: string; verification: "manual" | "cdp" }
  | { kind: "login_verifying"; sessionId: string }
  | { kind: "manual_login"; sessionId: string; title: string; message: string }
  | { kind: "password_expired"; sessionId: string; clientId: string; title: string; message: string }
  | { kind: "password_expired_edit"; sessionId: string; clientId: string }
  | { kind: "automation_rejected"; sessionId: string; title: string; message: string }
  | { kind: "cdp_adopt_credentials"; sessionId: string; title: string; message: string; detail?: string }
  | { kind: "cdp_login"; sessionId: string; title: string; message: string; canImport: boolean }
  | { kind: "cdp_close_choice"; sessionId: string; title: string; message: string }
  | { kind: "wrong_password"; sessionId: string; clientId: string; title: string; message: string }
  | { kind: "profile_confirm"; sessionId: string; title: string; message: string; requirement: PortalProfileRequirement["requirement"] }
  | { kind: "profile_sync"; sessionId: string; title: string; message: string; warning: string };

export function buildFallbackStatus(message: string): PortalStatus {
  return {
    state: "browser_closed",
    sessionId: "",
    browserRunning: false,
    loggedIn: false,
    message,
    workflowState: "idle",
    workflowMessage: "",
  };
}

export function toConnectionLabel(status: PortalStatus): string {
  if (status.state === "logged_in") {
    return "Connected";
  }
  if (status.state === "logged_out") {
    return "Login required";
  }
  return "Not connected";
}

export function isBrowserClosedStatus(status: PortalStatus): boolean {
  return status.state === "browser_closed" || !status.browserRunning;
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}
