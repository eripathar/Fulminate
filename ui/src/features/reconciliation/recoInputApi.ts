import { requestFormData, requestJson } from "../../api/client";
import type { UploadedInputFile } from "./purchaseRecoRecords";

type InputResponse = { stored_path: string; file_name: string; sheet_names: string[] };
type InputPayload = { baseDir: string; gstinFolder: string };

function map(response: InputResponse): UploadedInputFile {
  return { storedPath: response.stored_path, fileName: response.file_name, sheetNames: response.sheet_names };
}

export async function uploadRecoInput(url: string, payload: InputPayload & { kind: string; file: File }): Promise<UploadedInputFile> {
  const form = new FormData();
  form.append("base_dir", payload.baseDir); form.append("gstin_folder", payload.gstinFolder);
  form.append("kind", payload.kind); form.append("file", payload.file);
  return map(await requestFormData<InputResponse>(url, form, { method: "POST" }));
}

export async function selectExistingRecoInput(url: string, payload: InputPayload & { path: string }): Promise<UploadedInputFile> {
  return map(await requestJson<InputResponse>(url, { method: "POST", body: JSON.stringify({ base_dir: payload.baseDir, gstin_folder: payload.gstinFolder, path: payload.path }) }));
}
