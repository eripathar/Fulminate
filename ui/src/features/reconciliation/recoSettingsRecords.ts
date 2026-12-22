import type { PurchaseRecoScoreWeightGroup } from "./purchaseRecoRecords";
import type { RecoKind } from "./records";

export type RecoSettingsValue = string | number | boolean;
export type RecoSettingsMap = Record<string, RecoSettingsValue>;

export type RecoSettingsOption = {
  value: string;
  label: string;
  disabled?: boolean;
  description?: string;
};

export type RecoCheckboxGroupItem = {
  id: string;
  label: string;
  binding: string[];
};

export type RecoSettingsField =
  | {
      id: string;
      kind: "number" | "integer" | "boolean" | "select_field";
      label: string;
      minimum?: number;
      maximum?: number;
      disabled?: boolean;
      staticValue?: string | boolean;
      width?: "short_inline";
      presentation?: "segmented";
      prefix?: string;
      suffix?: string;
      options?: RecoSettingsOption[];
    }
  | {
      id: string;
      kind: "checkbox_group";
      label: string;
      items: RecoCheckboxGroupItem[];
    }
  | {
      id: string;
      kind: "exclude_inline";
      label: string;
      items: RecoCheckboxGroupItem[];
    };

export type RecoTierMatrixCell =
  | { kind: "text"; value: string }
  | { kind: "field"; fieldId: string; fieldKind: "number" | "integer" | "percentage" | "boolean"; suffix?: string; prefix?: string };

export type RecoTierMatrixRow = {
  label: string;
  cells: RecoTierMatrixCell[];
};

export type RecoFieldGroupSection = {
  id: string;
  kind: "field_group";
  title: string;
  layout: "stack" | "grid_2";
  fields: RecoSettingsField[];
  checkboxes?: Array<{
    id: string;
    kind: "checkbox_group";
    label: string;
    binding: string[];
  }>;
  note?: string;
};

export type RecoTierMatrixSection = {
  id: string;
  kind: "tier_matrix";
  title: string;
  columns: string[];
  rows: RecoTierMatrixRow[];
  action?: {
    kind: "score_weights_action";
    label: string;
  };
};

export type RecoCompactPass2Section = {
  id: string;
  kind: "compact_pass2";
  title: string;
  fields: RecoSettingsField[];
  note?: string;
  action?: {
    kind: "score_weights_action";
    label: string;
  };
};

export type RecoCheckboxGroupSection = {
  id: string;
  kind: "checkbox_group";
  title: string;
  fields: RecoSettingsField[];
};

export type RecoSettingsSection = RecoFieldGroupSection | RecoTierMatrixSection | RecoCompactPass2Section | RecoCheckboxGroupSection;

export type RecoUiSchema = {
  basicSections: RecoSettingsSection[];
  advancedSections: RecoSettingsSection[];
};

export type SharedRecoSettingsSetup = {
  profileId: string;
  recoKind: RecoKind;
  schemaVersion: number;
  fyOptions: string[];
  defaultFy: string;
  periodRows: Array<{
    period: string;
    label: string;
    status: string;
    selected: boolean;
    selectable: boolean;
  }>;
  effectiveSettings: RecoSettingsMap;
  uiSchema: RecoUiSchema;
  scoreWeights: PurchaseRecoScoreWeightGroup[];
  advancedOpen: boolean;
};
