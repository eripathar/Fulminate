import type { Dispatch, SetStateAction } from "react";
import { getPortalProfileSyncStatus } from "../../features/clients/api";
import type { PortalProfileSyncStatus } from "../../features/clients/records";
import { sleep, type PortalWorkflowModalState } from "./portalStatusState";

export async function pollPortalProfileSync(
  sessionId: string,
  setWorkflowModal: Dispatch<SetStateAction<PortalWorkflowModalState>>,
): Promise<void> {
  for (let index = 0; index < 240; index += 1) {
    const status: PortalProfileSyncStatus = await getPortalProfileSyncStatus(sessionId);
    const normalizedState = (status.state || "").trim().toLowerCase();
    const isBootstrapGap =
      (normalizedState === "" || normalizedState === "idle")
      && !status.warning
      && !status.error
      && index < 5;

    if (isBootstrapGap) {
      setWorkflowModal({
        kind: "profile_sync",
        sessionId,
        title: "Downloading Client Profile",
        message: status.message || "Preparing client profile sync...",
        warning: "",
      });
      await sleep(800);
      continue;
    }

    setWorkflowModal({
      kind: "profile_sync",
      sessionId,
      title: "Downloading Client Profile",
      message: status.message || "Syncing client profile...",
      warning: status.warning,
    });
    if (normalizedState !== "running") {
      if (normalizedState === "warning") {
        setWorkflowModal({
          kind: "profile_sync",
          sessionId,
          title: "Client Profile Sync Warning",
          message: status.message || "Client profile sync finished with warnings.",
          warning: status.warning || status.error,
        });
        await sleep(1800);
      }
      if (normalizedState === "error") {
        setWorkflowModal({
          kind: "profile_sync",
          sessionId,
          title: "Client Profile Sync Warning",
          message: "Client profile sync failed. Continuing without profile sync.",
          warning: status.error || status.warning,
        });
        await sleep(1800);
      }
      setWorkflowModal({ kind: "none" });
      return;
    }
    await sleep(800);
  }
  setWorkflowModal({ kind: "none" });
}
