import { requestJson } from "../../api/client";

export type PurchaseMappingInspection = {
  sheet_name: string;
  sheet_names: string[];
  header_row: number;
  scan_end_row: number;
  header_candidates: { row: number; cells: string[] }[];
  source_columns: { index: number; label: string }[];
  column_mapping: Record<string, number>;
  match_kinds: Record<string, string>;
  import_mode: "normal" | "minimal" | "incomplete";
  requires_mapping_review?: boolean;
  missing_normal_fields: string[];
  preview_rows: Record<string, unknown>[];
};

export function inspectPurchaseColumns(path: string, headerRow?: number, mapping?: Record<string, number>, sheetName?: string) {
  return requestJson<PurchaseMappingInspection>("/api/reco/purchase-import/inspect", {
    method: "POST",
    body: JSON.stringify({ path, header_row: headerRow ?? null, column_mapping: mapping ?? null, sheet_name: sheetName ?? null }),
  });
}
