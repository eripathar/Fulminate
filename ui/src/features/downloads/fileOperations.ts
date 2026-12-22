import { isTauri, openNativeFile, revealNativeFile } from "../../lib/native";
import { requestJson } from "../../api/client";

export function encodeArtifactId(period: string, columnKey: string, fileIndex: number): string {
  return btoa(`${period}|${columnKey}|${fileIndex}`);
}

async function fileAction(action: "open" | "reveal", gstinFolder: string, artifactId?: string): Promise<void> {
  if (!artifactId) throw new Error("Reload Downloads before opening this file.");
  await requestJson(`/api/downloads/files/${encodeURIComponent(artifactId)}/${action}?gstin_folder=${encodeURIComponent(gstinFolder)}`, { method: "POST" });
}

// Both desktop and browser callers resolve the selected permanent identity in the sidecar.
export async function openDownloadFile(_period: string, _columnKey: string, _fileIndex: number, gstinFolder: string, absoluteFilePath?: string, artifactId?: string): Promise<void> {
  // Other matrix pages still use native paths; indexed returns always supply an ID.
  if (!artifactId && absoluteFilePath && isTauri()) {
    if (!await openNativeFile(absoluteFilePath)) throw new Error("Could not open this file.");
    return;
  }
  return fileAction("open", gstinFolder, artifactId);
}

export async function revealDownloadFile(_period: string, _columnKey: string, _fileIndex: number, gstinFolder: string, absoluteFilePath?: string, artifactId?: string): Promise<void> {
  if (!artifactId && absoluteFilePath && isTauri()) {
    if (!await revealNativeFile(absoluteFilePath)) throw new Error("Could not reveal this file.");
    return;
  }
  return fileAction("reveal", gstinFolder, artifactId);
}
