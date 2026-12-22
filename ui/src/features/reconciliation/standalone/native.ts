import { Channel, invoke } from "@tauri-apps/api/core";
import type { UploadedInputFile } from "../purchaseRecoRecords";
import type { PurchaseMappingInspection } from "../purchaseColumnMappingApi";

type Kind = "purchase" | "returns" | "tally";

export function request<T>(operation: string, data: object = {}, onProgress?: (message: string) => void) {
  const payload = { operation, ...data };
  return onProgress
    ? invoke<T>("reco_run", { payload, progress: new Channel<string>(onProgress) })
    : invoke<T>("reco_request", { payload });
}

export const inspectColumns = (source: string, headerRow?: number, mapping?: Record<string, number>, sheetName?: string) =>
  request<PurchaseMappingInspection>("inspect", { source, header_row: headerRow, column_mapping: mapping, sheet_name: sheetName });

export const pick = (kind: Kind) => invoke<UploadedInputFile[]>("reco_pick", { kind });
export const save = (template: boolean) => invoke<string | null>("reco_save", { template });
export const openSavedWorkbook = (folder: boolean) => invoke<void>("open_saved_workbook", { folder });
export const stop = () => invoke<void>("reco_cancel");

export async function stage(kind: Kind, file: File) {
  const name = new TextEncoder().encode(file.name);
  const start = name.length + 1;
  if (start + file.size > 64 * 1024 * 1024) throw new Error("Use Browse for files over 64 MiB.");
  const body = new Uint8Array(start + file.size);
  body.set(name);
  body.set(new Uint8Array(await file.arrayBuffer()), start);
  return invoke<UploadedInputFile>("reco_drop", body, { headers: { "x-reco-kind": kind } });
}

export function message(error: unknown) {
  if (error instanceof DOMException && error.name === "NotReadableError") return "The file is currently in use. Close it and try again.";
  return error instanceof Error ? error.message : String(error);
}
