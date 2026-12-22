import type { ClientRecord } from "../clients/records";
import type { ChatMessage } from "./records";

export function newChatMessage(role: ChatMessage["role"], text: string): ChatMessage {
  return {
    id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
    role,
    text,
  };
}

export function clientLabel(client: ClientRecord | null | undefined): string {
  const tradeName = String(client?.name || "").trim();
  if (tradeName) {
    return tradeName;
  }
  const displayName = String(client?.displayName || "").trim();
  if (
    displayName
    && displayName !== client?.username
    && !/\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]/i.test(displayName)
  ) {
    return displayName;
  }
  return "";
}

export function sanitizeChatText(text: string): string {
  return String(text || "")
    .replace(/\b\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]\b/gi, "[identifier hidden]")
    .replace(/\b[A-Za-z]:\\(?:[^\\\r\n]+\\)*[^\\\r\n]*/g, "[path hidden]");
}
