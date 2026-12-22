import { requestJson } from "../../api/client";
import type { PurchaseRecoScoreWeightGroup } from "./purchaseRecoRecords";
import type { RecoKind } from "./records";
import type { RecoSettingsMap, RecoSettingsSection, RecoUiSchema, SharedRecoSettingsSetup } from "./recoSettingsRecords";

type SharedRecoSettingsApiResponse = {
  profile_id: string;
  reco_kind: RecoKind;
  schema_version: number;
  fy_options: string[];
  default_fy: string;
  period_rows: Array<{
    period: string;
    label: string;
    status: string;
    selected: boolean;
    selectable: boolean;
  }>;
  effective_settings: RecoSettingsMap;
  ui_schema: {
    basic_sections: RecoUiSchema["basicSections"];
    advanced_sections: RecoUiSchema["advancedSections"];
  };
  score_weights: PurchaseRecoScoreWeightGroup[];
  advanced_open: boolean;
};

type ApiRecoSettingsField = {
  id: string;
  kind: "number" | "integer" | "boolean" | "select_field";
  label: string;
  minimum?: number;
  maximum?: number;
  disabled?: boolean;
  static_value?: string | boolean;
  width?: "short_inline";
  presentation?: "segmented";
  prefix?: string;
  suffix?: string;
  options?: Array<{ value: string; label: string; disabled?: boolean; description?: string }>;
};

type ApiRecoSettingsSection =
  | {
      id: string;
      kind: "field_group";
      title: string;
      layout: "stack" | "grid_2";
      fields: ApiRecoSettingsField[];
      checkboxes?: Array<{
        id: string;
        kind: "checkbox_group";
        label: string;
        binding: string[];
      }>;
      note?: string;
    }
  | {
      id: string;
      kind: "tier_matrix";
      title: string;
      columns: string[];
      rows: Array<{
        label: string;
        cells: Array<
          | { kind: "text"; value: string }
          | { kind: "field"; field_id: string; field_kind: "number" | "integer" | "percentage" | "boolean"; suffix?: string; prefix?: string }
        >;
      }>;
      action?: {
        kind: "score_weights_action";
        label: string;
      };
    }
  | {
      id: string;
      kind: "checkbox_group";
      title: string;
      fields: ApiRecoSettingsField[];
    }
  | {
      id: string;
      kind: "compact_pass2";
      title: string;
      fields: ApiRecoSettingsField[];
      note?: string;
      action?: {
        kind: "score_weights_action";
        label: string;
      };
    };

export async function fetchSharedRecoSettings(
  baseDir: string,
  gstinFolder: string,
  recoKind: Extract<RecoKind, "purchase_vs_2b" | "gstr8a_vs_2b" | "sales_vs_gstr1" | "random_reco" | "outward_vs_ewb_einv">,
): Promise<SharedRecoSettingsSetup> {
  const params = new URLSearchParams({
    base_dir: baseDir,
    gstin_folder: gstinFolder,
    reco_kind: recoKind,
  });
  const response = await requestJson<SharedRecoSettingsApiResponse>(`/api/reco/setup?${params.toString()}`);
  return normalizeSharedRecoSettingsResponse(response);
}

export async function saveSharedRecoSettings(payload: {
  recoKind: Extract<RecoKind, "purchase_vs_2b" | "gstr8a_vs_2b" | "sales_vs_gstr1" | "random_reco" | "outward_vs_ewb_einv">;
  effectiveSettings: RecoSettingsMap;
  advancedOpen: boolean;
}): Promise<SharedRecoSettingsSetup> {
  const response = await requestJson<SharedRecoSettingsApiResponse>("/api/reco/save-settings", {
    method: "POST",
    body: JSON.stringify({
      reco_kind: payload.recoKind,
      effective_settings: payload.effectiveSettings,
      advanced_open: payload.advancedOpen,
    }),
  });
  return normalizeSharedRecoSettingsResponse(response);
}

export function normalizeSharedRecoSettingsResponse(response: SharedRecoSettingsApiResponse): SharedRecoSettingsSetup {
  return {
    profileId: response.profile_id,
    recoKind: response.reco_kind,
    schemaVersion: response.schema_version,
    fyOptions: response.fy_options,
    defaultFy: response.default_fy,
    periodRows: response.period_rows,
    effectiveSettings: response.effective_settings,
    uiSchema: {
      basicSections: normalizeSections(response.ui_schema.basic_sections as ApiRecoSettingsSection[]),
      advancedSections: normalizeSections(response.ui_schema.advanced_sections as ApiRecoSettingsSection[]),
    },
    scoreWeights: response.score_weights ?? [],
    advancedOpen: response.advanced_open,
  };
}

export function normalizeSections(sections: ApiRecoSettingsSection[]): RecoSettingsSection[] {
  return sections.map((section) => {
    if (section.kind === "field_group") {
      return {
        ...section,
        fields: section.fields.map(normalizeField),
      };
    }
    if (section.kind === "checkbox_group") {
      return {
        ...section,
        fields: section.fields.map(normalizeField),
      };
    }
    if (section.kind === "compact_pass2") {
      return {
        ...section,
        fields: section.fields.map(normalizeField),
      };
    }
    return {
      ...section,
      rows: section.rows.map((row) => ({
        ...row,
        cells: row.cells.map((cell) =>
          cell.kind === "field"
            ? {
                kind: "field" as const,
                fieldId: cell.field_id,
                fieldKind: cell.field_kind,
                suffix: cell.suffix,
                prefix: cell.prefix,
              }
            : cell,
        ),
      })),
    };
  });
}

function normalizeField(field: ApiRecoSettingsField) {
  return {
    ...field,
    staticValue: field.static_value,
  };
}
