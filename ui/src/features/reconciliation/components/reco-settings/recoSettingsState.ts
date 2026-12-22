import type { RecoSettingsMap, RecoSettingsSection, RecoSettingsValue, RecoUiSchema } from "../../recoSettingsRecords";

export type RecoSettingsDraft = Record<string, string | boolean>;

export function createRecoSettingsDraft(settings: RecoSettingsMap, uiSchema: RecoUiSchema): RecoSettingsDraft {
  const draft: RecoSettingsDraft = {};
  for (const field of collectFields(uiSchema)) {
    if (typeof field.staticValue === "string" || typeof field.staticValue === "boolean") {
      draft[field.id] = field.staticValue;
      continue;
    }
    const value = settings[field.id];
    draft[field.id] = field.kind === "boolean" ? Boolean(value) : String(value ?? "");
  }
  return draft;
}

export function parseRecoSettingsDraft(
  draft: RecoSettingsDraft,
  settings: RecoSettingsMap,
  uiSchema: RecoUiSchema,
): RecoSettingsMap {
  const next: RecoSettingsMap = { ...settings };
  for (const field of collectFields(uiSchema)) {
    if (field.disabled || typeof field.staticValue === "string" || typeof field.staticValue === "boolean") {
      continue;
    }
    const raw = draft[field.id];
    if (field.kind === "boolean") {
      next[field.id] = Boolean(raw);
      continue;
    }
    if (field.kind === "select_field") {
      const text = String(raw ?? "").trim();
      if (!text) {
        throw new Error(`Select ${field.label}.`);
      }
      if (field.options?.some((option) => option.value === text && option.disabled)) {
        throw new Error(`${field.label} is not available yet.`);
      }
      next[field.id] = text;
      continue;
    }
    if (field.kind !== "number" && field.kind !== "integer") {
      continue;
    }
    const text = String(raw ?? "").trim();
    if (!text) {
      throw new Error(`Enter a value for ${field.label}.`);
    }
    const numeric = field.kind === "integer" ? Math.trunc(Number(text)) : Number(text);
    if (!Number.isFinite(numeric)) {
      throw new Error(`Enter a valid value for ${field.label}.`);
    }
    if (typeof field.minimum === "number" && numeric < field.minimum) {
      throw new Error(`${field.label} must be at least ${field.minimum}.`);
    }
    if (typeof field.maximum === "number" && numeric > field.maximum) {
      throw new Error(`${field.label} must be at most ${field.maximum}.`);
    }
    next[field.id] = numeric;
  }
  validateTierTriplet(next, "pass1_doc_value_exact_tol", "pass1_doc_value_strong_tol", "pass1_doc_value_probable_tol", "Doc. Value");
  validateTierTriplet(next, "pass1_taxable_exact_tol", "pass1_taxable_strong_tol", "pass1_taxable_probable_tol", "Taxable");
  validateTierTriplet(next, "pass1_tax_exact_tol", "pass1_tax_strong_tol", "pass1_tax_probable_tol", "Tax");
  validateTierTriplet(next, "pass1_date_exact_tol_days", "pass1_date_strong_tol_days", "pass1_date_probable_tol_days", "Date");
  validateScoreTriplet(next);
  return next;
}

export function collectFields(uiSchema: RecoUiSchema) {
  const fields: Array<{
    id: string;
    kind: "number" | "integer" | "boolean" | "select_field";
    label: string;
    minimum?: number;
    maximum?: number;
    disabled?: boolean;
    staticValue?: string | boolean;
    width?: "short_inline";
    prefix?: string;
    suffix?: string;
    options?: Array<{ value: string; label: string; disabled?: boolean; description?: string }>;
  }> = [];
  const sections: RecoSettingsSection[] = [...uiSchema.basicSections, ...uiSchema.advancedSections];
  for (const section of sections) {
    if (section.kind === "field_group" || section.kind === "checkbox_group" || section.kind === "compact_pass2") {
      for (const field of section.fields) {
        if (field.kind === "checkbox_group" || field.kind === "exclude_inline") {
          for (const item of field.items) {
            for (const bindingId of item.binding) {
              if (!fields.some((f) => f.id === bindingId)) {
                fields.push({ id: bindingId, kind: "boolean" as const, label: item.label });
              }
            }
          }
          continue;
        }
        if (field.kind === "number" || field.kind === "integer" || field.kind === "boolean" || field.kind === "select_field") {
          if (fields.some((item) => item.id === field.id)) {
            continue;
          }
          fields.push(field);
        }
      }
      if (section.kind === "field_group") {
        for (const checkbox of section.checkboxes ?? []) {
          for (const bindingId of checkbox.binding) {
            if (!fields.some((field) => field.id === bindingId)) {
              fields.push({ id: bindingId, kind: "boolean", label: checkbox.label });
            }
          }
        }
      }
      continue;
    }
    for (const row of section.rows) {
      for (const cell of row.cells) {
        if (cell.kind !== "field") {
          continue;
        }
        if (fields.some((item) => item.id === cell.fieldId)) {
          continue;
        }
        fields.push({
          id: cell.fieldId,
          kind: cell.fieldKind === "percentage" ? "number" : cell.fieldKind,
          label: row.label,
          minimum: cell.fieldKind === "percentage" ? 0 : undefined,
          maximum: cell.fieldKind === "percentage" ? 100 : undefined,
        });
      }
    }
  }
  return fields;
}

export function formatFieldValue(value: RecoSettingsValue | undefined): string {
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  return String(value ?? "");
}

function validateTierTriplet(settings: RecoSettingsMap, exactKey: string, strongKey: string, probableKey: string, label: string) {
  const exact = Number(settings[exactKey] ?? 0);
  const strong = Number(settings[strongKey] ?? 0);
  const probable = Number(settings[probableKey] ?? 0);
  if (exact > strong || strong > probable) {
    throw new Error(`${label} tiers must be Exact <= Strong <= Probable.`);
  }
}

function validateScoreTriplet(settings: RecoSettingsMap) {
  const exact = Number(settings.pass2_exact_score ?? 0);
  const strong = Number(settings.pass2_strong_score ?? 0);
  const probable = Number(settings.pass2_probable_score ?? 0);
  if (exact < strong || strong < probable) {
    throw new Error("2nd pass min scores must be Exact >= Strong >= Probable.");
  }
}
