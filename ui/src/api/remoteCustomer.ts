import { requestJson } from "./client";

type Customer = { client_id: string; gstin_folder: string; gstin: string };

export async function resolveRemoteCustomer(selection: { gstinFolder?: string; gstin?: string }): Promise<string> {
  if (!selection.gstinFolder && !selection.gstin) throw new Error("Select a customer first.");
  const response = await requestJson<{ clients: Customer[] }>("/api/remote/clients");
  const matches = response.clients.filter((client) =>
    (!selection.gstinFolder || client.gstin_folder === selection.gstinFolder)
    && (!selection.gstin || client.gstin === selection.gstin));
  if (matches.length !== 1) throw new Error("Reload customers and select the customer again.");
  return matches[0].client_id;
}
