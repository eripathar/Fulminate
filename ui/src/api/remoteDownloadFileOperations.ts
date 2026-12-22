import { downloadRemoteFile } from "./remoteTransfers";
import { resolveRemoteCustomer } from "./remoteCustomer";

export function encodeArtifactId(): string {
  throw new Error("Reload Downloads to obtain the saved file identity.");
}

export async function openDownloadFile(
  _period: string, _columnKey: string, _fileIndex: number, gstinFolder: string,
  _absoluteFilePath?: string, artifactId?: string,
): Promise<void> {
  if (!artifactId) throw new Error("Reload Downloads before downloading this file.");
  const clientId = await resolveRemoteCustomer({ gstinFolder });
  await downloadRemoteFile(artifactId, { client_id: clientId });
}

export async function revealDownloadFile(): Promise<void> {
  throw new Error("Opening a folder on the runtime machine is available in the desktop app.");
}
