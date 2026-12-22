import { useCallback, type Dispatch, type SetStateAction } from "react";
import { startCdpPortalAdoption, submitCdpPortalAdoptionCredentials } from "../../features/clients/api";
import type { PortalWorkflowModalState } from "./portalStatusState";

type UsePortalCdpAdoptionArgs = {
  workflowModal: PortalWorkflowModalState;
  setWorkflowModal: Dispatch<SetStateAction<PortalWorkflowModalState>>;
  pollPortalLogin: (sessionId: string) => Promise<unknown>;
};

export function usePortalCdpAdoption({ workflowModal, setWorkflowModal, pollPortalLogin }: UsePortalCdpAdoptionArgs) {
  const showCredentialsPrompt = useCallback((sessionId: string, detail = "") => {
    setWorkflowModal({
      kind: "cdp_adopt_credentials",
      sessionId,
      title: "Continue GST Login",
      message: "Enter your GST portal username and password to continue in a separate system browser. These values are used for this login only.",
      detail,
    });
  }, [setWorkflowModal]);

  const continueAdoption = useCallback(async (sessionId: string) => {
    setWorkflowModal({ kind: "login_connecting", sessionId });
    await pollPortalLogin(sessionId);
  }, [pollPortalLogin, setWorkflowModal]);

  const startCdpAdoptionFlow = useCallback(async () => {
    if (workflowModal.kind !== "automation_rejected") return;
    const { sessionId } = workflowModal;
    setWorkflowModal({ kind: "cdp_login", sessionId, title: "Opening System Browser", message: "Preparing a separate system browser for GST login...", canImport: false });
    try {
      const result = await startCdpPortalAdoption(sessionId);
      if (result.workflowState === "credentials_required") {
        showCredentialsPrompt(sessionId);
      } else if (result.workflowState === "error" || result.workflowState === "automation_rejected") {
        setWorkflowModal({ kind: "automation_rejected", sessionId, title: "System Browser Login Failed", message: result.message || "Could not continue GST login in the system browser." });
      } else {
        await continueAdoption(sessionId);
      }
    } catch (error) {
      setWorkflowModal({ kind: "automation_rejected", sessionId, title: "System Browser Login Failed", message: error instanceof Error ? error.message : "Could not continue GST login in the system browser." });
    }
  }, [continueAdoption, setWorkflowModal, showCredentialsPrompt, workflowModal]);

  const submitAdoptionCredentials = useCallback(async (username: string, password: string) => {
    if (workflowModal.kind !== "cdp_adopt_credentials") return;
    const { sessionId } = workflowModal;
    setWorkflowModal({ kind: "cdp_login", sessionId, title: "Continuing GST Login", message: "Preparing GST login with the supplied credentials...", canImport: false });
    try {
      const result = await submitCdpPortalAdoptionCredentials(sessionId, username, password);
      if (result.workflowState === "credentials_required") {
        showCredentialsPrompt(sessionId, result.message || "Enter your GST portal credentials to continue.");
      } else if (result.workflowState === "error" || result.workflowState === "automation_rejected") {
        setWorkflowModal({ kind: "automation_rejected", sessionId, title: "System Browser Login Failed", message: result.message || "Could not continue GST login in the system browser." });
      } else {
        await continueAdoption(sessionId);
      }
    } catch (error) {
      showCredentialsPrompt(sessionId, error instanceof Error ? error.message : "Could not submit the GST portal credentials.");
    }
  }, [continueAdoption, setWorkflowModal, showCredentialsPrompt, workflowModal]);

  return { startCdpAdoptionFlow, submitAdoptionCredentials };
}
