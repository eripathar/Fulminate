import { requestJson } from "./client";
import { resolveRemoteCustomer } from "./remoteCustomer";
import { getRemoteUpload, sendRemoteUploadSlot, type RemoteUpload } from "./remoteTransfers";
import { projectRemoteOutputs } from "./remoteOutputPaths";
import { ambiguousTransferFailure, recoverRemoteCommit } from "./remoteTransferRecovery";

const inputCustomers = new Map<string, string>();
const workflowCustomers = new Map<string, string>();
const inputWorkflows = new Map<string, string>();
export function rememberProcessingCustomer(workflow: string, clientId: string): void { workflowCustomers.set(workflow, clientId); }
export function processingCustomer(workflow?: string, inputId?: string): string {
  const clientId = inputId ? inputCustomers.get(inputId) : workflowCustomers.get(workflow || "");
  if (!clientId) throw new Error("Select a customer and reload this workflow before continuing.");
  return clientId;
}
export function rememberProcessingInput(inputId: string, clientId: string, workflow?: string): void {
  inputCustomers.set(inputId, clientId);
  if (workflow) inputWorkflows.set(inputId, workflow);
}
export function processingInputWorkflow(inputId: string): string {
  const workflow = inputWorkflows.get(inputId);
  if (!workflow) throw new Error("Reload this input through its workflow before selecting it.");
  return workflow;
}
export function requireProcessingInput(value: unknown, clientId: string): string {
  if (typeof value !== "string" || inputCustomers.get(value) !== clientId) throw new Error("Select an uploaded input or saved application record for this customer.");
  return value;
}
export function registerProcessingResponse(value: unknown, clientId: string, workflow?: string): void {
  if (!value || typeof value !== "object") return;
  if (Array.isArray(value)) { value.forEach((item) => registerProcessingResponse(item, clientId, workflow)); return; }
  const record = value as Record<string, unknown>;
  if (typeof record.input_id === "string") rememberProcessingInput(record.input_id, clientId, workflow);
  Object.values(record).forEach((item) => registerProcessingResponse(item, clientId, workflow));
}

export async function uploadProcessingFiles(workflow: string, files: File[], clientId: string): Promise<Record<string, unknown>[]> {
  const upload = await requestJson<RemoteUpload>("/api/remote/processing/inputs/authorize", {
    method: "POST", body: JSON.stringify({ client_id: clientId, workflow, files: files.map((file) => ({ filename: file.name, byte_size: file.size })) }),
  });
  if (upload.slots.length !== files.length) throw new Error("Upload authorization did not cover the selected files.");
  for (let index = 0; index < files.length; index += 1) {
    const slot = upload.slots[index];
    try { await sendRemoteUploadSlot(upload.upload_id, slot, files[index], clientId); }
    catch (cause) {
      if (!ambiguousTransferFailure(cause)) throw cause;
      const status = await getRemoteUpload(upload.upload_id, clientId).catch(() => null);
      if (!status?.slots.find((item) => item.slot_id === slot.slot_id)?.sha256) throw cause;
    }
  }
  const status = await recoverRemoteCommit(upload.upload_id, clientId, () => requestJson<RemoteUpload>(`/api/remote/processing/inputs/${encodeURIComponent(upload.upload_id)}/retain`, {
    method: "POST", body: JSON.stringify({ client_id: clientId, workflow }),
  }));
  const retained = status.result as { inputs?: Record<string, unknown>[] } | undefined;
  if (!retained || !Array.isArray(retained.inputs)) throw new Error("Inputs have not finished processing. Refresh their upload status before retrying.");
  for (const input of retained.inputs) rememberProcessingInput(String(input.input_id), clientId, workflow);
  rememberProcessingCustomer(workflow, clientId);
  return retained.inputs;
}

export async function adaptProcessingUpload(path: string, form: FormData): Promise<unknown> {
  const supported = ["/api/reco/upload-input", "/api/reco/input/upload", "/api/reco/outward/upload"];
  if (!supported.includes(path)) return undefined;
  const clientId = await resolveRemoteCustomer({ gstinFolder: String(form.get("gstin_folder") || "") });
  const kind = String(form.get("kind") || "");
  const workflow = path === "/api/reco/outward/upload" ? "outward_vs_ewb_einv"
    : kind === "sales_register" ? "sales_vs_gstr1" : kind === "random_reco_input" ? "random_reco"
      : kind === "gstr8a_annual" ? "gstr8a_vs_2b" : "purchase_vs_2b";
  const file = form.get("file");
  if (!(file instanceof File)) throw new Error("Select a file on this PC.");
  const inputs = await uploadProcessingFiles(workflow, [file], clientId);
  if (path === "/api/reco/outward/upload") {
    const response = await requestJson("/api/remote/reco/outward/inspect", {
      method: "POST", body: JSON.stringify({ client_id: clientId, input_id: inputs[0].input_id, kind,
        existing_hashes: String(form.get("existing_hashes") || "").split(",").filter(Boolean),
        expected_gstin: String(form.get("expected_gstin") || ""), period: String(form.get("period") || "") }),
    });
    registerProcessingResponse(response, clientId, workflow);
    return projectRemoteOutputs(response, clientId);
  }
  return projectRemoteOutputs(inputs[0], clientId);
}
