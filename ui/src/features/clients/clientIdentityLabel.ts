import type { ClientRecord } from "./records";

export type ClientIdentityContext = "gst" | "income-tax" | "tds";

function trim(value: string | undefined | null): string {
  return value?.trim() ?? "";
}

export function formatClientIdentityLabel(
  client: Pick<ClientRecord, "gstin" | "username" | "itLogin" | "itTdsLogin">,
  context: ClientIdentityContext,
): string {
  const gstin = trim(client.gstin);
  const username = trim(client.username);
  const pan = trim(client.itLogin);
  const tan = trim(client.itTdsLogin);

  if (context === "income-tax") {
    return pan || "PAN";
  }

  if (context === "tds") {
    return tan || "TAN";
  }

  if (gstin) {
    return `${gstin} - ${username || pan || "User"}`;
  }

  return pan || "PAN";
}
