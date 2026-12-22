export const SOURCE_FILE_WARNING_EVENT = "fulminate:source-file-warning";

export function reportSourceFileWarnings(payload: unknown): void {
  if (!payload || typeof payload !== "object" || typeof window === "undefined") return;
  const response = payload as Record<string, unknown>;
  const messages = [response.last_message, response.message,
    ...(Array.isArray(response.messages) ? response.messages : []),
    ...(Array.isArray(response.warnings) ? response.warnings : [])];
  if (response.index_error === "INDEX_UPDATE_FAILED_AFTER_SAVE" || messages.some((message) => typeof message === "string" && message.startsWith("FILE_INDEX_WARNING:"))) {
    window.dispatchEvent(new CustomEvent(SOURCE_FILE_WARNING_EVENT, { detail: {
      jobId: String(response.job_id || (response.file as Record<string, unknown> | undefined)?.sha256 || "saved-import"),
      message: "The file index is unavailable. Processing can continue using validated originals. Use Rescan files in Downloads; saved files do not need another download.",
    } }));
  }
}
