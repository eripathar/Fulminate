import type { ClipboardEvent } from "react";

export function normalizeAllowedExtensions(extensions: readonly string[]): string[] {
  return extensions.map((extension) => extension.trim().toLowerCase()).filter(Boolean);
}

export function isAcceptedFileName(fileName: string, allowedExtensions: readonly string[]): boolean {
  const normalizedFileName = String(fileName || "").trim().toLowerCase();
  if (!normalizedFileName) {
    return false;
  }
  if (allowedExtensions.length === 0) {
    return true;
  }
  return normalizeAllowedExtensions(allowedExtensions).some((extension) => normalizedFileName.endsWith(extension));
}

export function extractFilesFromClipboard(event: ClipboardEvent<HTMLElement>): File[] {
  const clipboardFiles = Array.from(event.clipboardData.files ?? []);
  if (clipboardFiles.length > 0) {
    return clipboardFiles;
  }
  const clipboardItems = Array.from(event.clipboardData.items ?? []);
  return clipboardItems
    .filter((item) => item.kind === "file")
    .map((item) => item.getAsFile())
    .filter((file): file is File => Boolean(file));
}

export function extractPathFromClipboard(event: ClipboardEvent<HTMLElement>): string {
  return String(event.clipboardData.getData("text/plain") || "").trim().replace(/^"(.*)"$/, "$1");
}
