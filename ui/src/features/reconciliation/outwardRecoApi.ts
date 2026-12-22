import { requestFormData, requestJson } from "../../api/client";
import { normalizeSharedRecoSettingsResponse } from "./recoSettingsApi";
import type { SharedRecoSettingsSetup } from "./recoSettingsRecords";

export type OutwardSourceFile = {
  path: string;
  fileName: string;
  sha256: string;
  detected: boolean;
  gstin: string;
  period: string;
  sourceType: string;
  detectedSourceKind: "gst_portal" | "ewaybill_portal" | "";
};

type ApiSourceFile = {
  path: string;
  file_name: string;
  sha256: string;
  detected: boolean;
  gstin?: string;
  period?: string;
  source_type?: string;
  detected_source_kind?: "gst_portal" | "ewaybill_portal" | "";
};

export type OutwardFileChoice = { period: string; section: string; paths: string[]; source: "gst_portal_ewb" | "ewaybill_portal_ewb" | "einvoice" };

type OutwardSetupApiResponse = {
  file_choices?: OutwardFileChoice[];
  fy_options: string[];
  default_fy: string;
  period_rows: SharedRecoSettingsSetup["periodRows"];
  gst_portal_ewb: ApiSourceFile[];
  ewaybill_portal_ewb: ApiSourceFile[];
  einvoice: ApiSourceFile[];
  settings: Parameters<typeof normalizeSharedRecoSettingsResponse>[0];
};

export type OutwardSetup = {
  fileChoices: OutwardFileChoice[];
  fyOptions: string[];
  defaultFy: string;
  periodRows: SharedRecoSettingsSetup["periodRows"];
  gstPortalEwb: OutwardSourceFile[];
  ewaybillPortalEwb: OutwardSourceFile[];
  einvoice: OutwardSourceFile[];
  settings: SharedRecoSettingsSetup;
};

function mapFile(file: ApiSourceFile): OutwardSourceFile {
  return {
    path: file.path,
    fileName: file.file_name,
    sha256: file.sha256,
    detected: file.detected,
    gstin: file.gstin ?? "",
    period: file.period ?? "",
    sourceType: file.source_type ?? "",
    detectedSourceKind: file.detected_source_kind ?? "",
  };
}

export async function fetchOutwardSetup(baseDir: string, gstinFolder: string, fy = ""): Promise<OutwardSetup> {
  const params = new URLSearchParams({ base_dir: baseDir, gstin_folder: gstinFolder, fy });
  const response = await requestJson<OutwardSetupApiResponse>(`/api/reco/outward/setup?${params.toString()}`);
  return {
    fileChoices: response.file_choices ?? [],
    fyOptions: response.fy_options,
    defaultFy: response.default_fy,
    periodRows: response.period_rows,
    gstPortalEwb: response.gst_portal_ewb.map(mapFile),
    ewaybillPortalEwb: response.ewaybill_portal_ewb.map(mapFile),
    einvoice: response.einvoice.map(mapFile),
    settings: normalizeSharedRecoSettingsResponse(response.settings),
  };
}

export async function selectOutwardSource(payload: {
  path: string;
  kind: "gstr1" | "ewb" | "einv";
  existingHashes: string[];
  expectedGstin?: string;
}): Promise<{ file?: OutwardSourceFile; duplicate: boolean; notice: string }> {
  const response = await requestJson<{ file?: ApiSourceFile; duplicate: boolean; notice: string }>("/api/reco/outward/select-existing", {
    method: "POST",
    body: JSON.stringify({
      path: payload.path,
      kind: payload.kind,
      existing_hashes: payload.existingHashes,
      expected_gstin: payload.expectedGstin ?? "",
    }),
  });
  return {
    file: response.file ? mapFile(response.file) : undefined,
    duplicate: response.duplicate,
    notice: response.notice,
  };
}

export async function uploadOutwardSource(payload: {
  baseDir: string;
  gstinFolder: string;
  kind: "gstr1" | "ewb" | "einv";
  file: File;
  existingHashes: string[];
  expectedGstin?: string;
  period?: string;
}): Promise<{ file?: OutwardSourceFile; duplicate: boolean; notice: string; needsMonth?: boolean; suggestedPeriod?: string; sampledDates?: number; mixedMonths?: boolean }> {
  const form = new FormData();
  form.append("base_dir", payload.baseDir);
  form.append("gstin_folder", payload.gstinFolder);
  form.append("kind", payload.kind);
  form.append("existing_hashes", payload.existingHashes.join(","));
  form.append("expected_gstin", payload.expectedGstin ?? "");
  form.append("period", payload.period ?? "");
  form.append("file", payload.file);
  const response = await requestFormData<{ file?: ApiSourceFile; duplicate: boolean; notice: string; needs_month?: boolean; suggested_period?: string; sampled_dates?: number; mixed_months?: boolean }>(
    "/api/reco/outward/upload",
    form,
    { method: "POST" },
  );
  return {
    file: response.file ? mapFile(response.file) : undefined,
    duplicate: response.duplicate,
    notice: response.notice,
    needsMonth: response.needs_month,
    suggestedPeriod: response.suggested_period,
    sampledDates: response.sampled_dates,
    mixedMonths: response.mixed_months,
  };
}

export async function createEwbTemplate(payload: {
  baseDir: string;
  gstinFolder: string;
}): Promise<{ storedPath: string; fileName: string }> {
  const response = await requestJson<{ stored_path: string; file_name: string }>("/api/reco/outward/ewb-template", {
    method: "POST",
    body: JSON.stringify({ base_dir: payload.baseDir, gstin_folder: payload.gstinFolder }),
  });
  return { storedPath: response.stored_path, fileName: response.file_name };
}
