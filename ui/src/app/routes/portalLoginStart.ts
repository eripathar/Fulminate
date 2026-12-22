import type { Dispatch, SetStateAction } from "react";
import { startPortalLogin } from "../../features/clients/api";
import type { PortalStatus } from "../../features/clients/records";
import {
  buildFallbackStatus,
  type PortalWorkflowModalState,
  type UsePortalStatusArgs,
} from "./portalStatusState";

export function createPortalLoginWait(sessionId: string) {
  let complete!: (status: PortalStatus) => void;
  const result = new Promise<PortalStatus>((resolve) => { complete = resolve; });
  return { sessionId, result, complete, profileStatus: null as PortalStatus | null };
}

export async function runPortalLoginStart(args: {
  sessionId: string;
  setWorkflowModal: Dispatch<SetStateAction<PortalWorkflowModalState>>;
  setPortalStatus: Dispatch<SetStateAction<PortalStatus | null>>;
  onSessionUpdate: UsePortalStatusArgs["onSessionUpdate"];
  pollPortalLogin: (sessionId: string) => Promise<PortalStatus>;
}): Promise<PortalStatus> {
  const { sessionId, setWorkflowModal, setPortalStatus, onSessionUpdate, pollPortalLogin } = args;
  setWorkflowModal({
    kind: "login_connecting",
    sessionId,
  });
  const loginStart = await startPortalLogin(sessionId);
  if ((loginStart.workflowState || "").trim().toLowerCase() === "error") {
    const next = buildFallbackStatus(loginStart.message || "Portal login could not start.");
    setPortalStatus(next);
    setWorkflowModal({ kind: "none" });
    onSessionUpdate({
      sessionId: null,
      connectionLabel: "Connection failed",
    });
    return next;
  }
  return pollPortalLogin(sessionId);
}
