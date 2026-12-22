import { createSessionFromClient } from "../../features/clients/api";
import type { SelectedClient } from "../../features/clients/records";
import type { UsePortalStatusArgs } from "./portalStatusState";

export async function createRecoverablePortalSession(args: {
  selectedClient: SelectedClient | null;
  defaultDownloadDir: string;
  onSessionUpdate: UsePortalStatusArgs["onSessionUpdate"];
  dismissedSessionIds: Set<string>;
}): Promise<string> {
  const { selectedClient, defaultDownloadDir, onSessionUpdate, dismissedSessionIds } = args;
  if (!selectedClient || !defaultDownloadDir) {
    throw new Error("Portal session is not ready.");
  }

  const session = await createSessionFromClient({
    clientId: selectedClient.clientId,
    username: selectedClient.username,
    downloadDir: defaultDownloadDir,
    gstin: selectedClient.gstin,
    gstinFolder: selectedClient.gstinFolder,
  });

  onSessionUpdate({
    sessionId: session.sessionId,
    connectionLabel: "Connecting...",
  });
  dismissedSessionIds.delete(session.sessionId);
  return session.sessionId;
}
