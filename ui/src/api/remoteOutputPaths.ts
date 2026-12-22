import { downloadRemoteFile } from "./remoteTransfers";

export type RemoteOutput = { file_id: string; filename: string; media_type: string; byte_size: number };
const outputs = new Map<string, { file: RemoteOutput; clientId?: string }>();

/** These compatibility values are opaque IDs, never runtime filesystem paths. */
export function registerRemoteOutput(file: RemoteOutput, clientId?: string): string {
  if (!file || typeof file.file_id !== "string" || !/^[a-zA-Z0-9_-]+$/.test(file.file_id) || typeof file.filename !== "string"
    || !file.filename || /[\\/\u0000-\u001f]/.test(file.filename) || typeof file.media_type !== "string"
    || !Number.isSafeInteger(file.byte_size) || file.byte_size < 0) throw new Error("The output descriptor is invalid.");
  outputs.set(file.file_id, { file, clientId });
  return file.file_id;
}

export function remoteOutputName(id: string): string { return outputs.get(id)?.file.filename ?? "Generated file"; }
export async function openOutputPath(id: string, _baseDir: string): Promise<void> {
  const output = outputs.get(id);
  if (!output) throw new Error("Refresh this result before downloading its file.");
  await downloadRemoteFile(output.file.file_id, { client_id: output.clientId });
}
export async function openOutputFolder(_id: string, _baseDir: string): Promise<void> {
  throw new Error("Download the result file to this PC.");
}

/** Preserve existing screen models while retaining download identity separately. */
export function projectRemoteOutputs(value: unknown, clientId?: string): unknown {
  if (Array.isArray(value)) return value.map((item) => projectRemoteOutputs(item, clientId));
  if (!value || typeof value !== "object") return value;
  const record = value as Record<string, unknown>;
  const projected = Object.fromEntries(Object.entries(record).map(([key, item]) => [key, projectRemoteOutputs(item, clientId)]));
  if (Array.isArray(record.input_ids)) projected.paths = record.input_ids;
  const files = Array.isArray(record.outputs) ? record.outputs as RemoteOutput[] : [];
  if (files.length) {
    projected.output_path = registerRemoteOutput(files[0], clientId);
    projected.output_name = files[0].filename;
    projected.output_paths = files.map((file) => registerRemoteOutput(file, clientId));
  }
  if (typeof record.input_id === "string") {
    projected.stored_path = record.input_id;
    projected.path = record.input_id;
    projected.file_name = record.file_name ?? record.filename;
    // A generated template remains an owned input and downloads through its output permission.
    if (files.length) outputs.set(record.input_id, { file: files[0], clientId });
  }
  return projected;
}
