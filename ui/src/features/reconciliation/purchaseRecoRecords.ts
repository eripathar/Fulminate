export type PurchaseRecoPeriodRow = {
  period: string;
  label: string;
  status: string;
  selected: boolean;
  selectable: boolean;
};

export type PurchaseRecoScoreWeightItem = {
  label: string;
  weight: string;
};

export type PurchaseRecoScoreWeightGroup = {
  title: string;
  items: PurchaseRecoScoreWeightItem[];
};

export type UploadedInputFile = {
  storedPath: string;
  fileName: string;
  sheetNames: string[];
};

export type TallyImportResult = {
  importRef: string;
  periods: string[];
  summary: string;
  rowCount: number;
  warning: string;
};

export type PurchaseReviewMissingPlan = {
  return_label?: string;
  labels?: string;
  periods?: string[];
  payload?: Record<string, unknown>;
};

export type PurchaseReviewNegativeRow = {
  row_id: number;
  source_row?: number;
  invoice_number: string;
  invoice_date: string;
  party: string;
  gstin: string;
  document_type?: string;
  taxable_value: number;
  cess?: number;
  invoice_value?: number;
  cgst: number;
  sgst: number;
  igst: number;
  selected?: boolean;
};

export type PurchaseReviewMissingInvoiceValueRow = {
  row_id: number;
  source_row?: number;
  invoice_number: string;
  invoice_date: string;
  party: string;
  gstin: string;
  document_type?: string;
  taxable_value: number;
  cess?: number;
  invoice_value?: number;
  cgst: number;
  sgst: number;
  igst: number;
  selected?: boolean;
};

export type PurchaseReviewSplitMember = {
  row_id?: number;
  source_row: number;
  document_type?: string;
  invoice_date?: string;
  invoice_value?: number;
  cess?: number;
  taxable_value: number;
  cgst: number;
  sgst: number;
  igst: number;
};

export type PurchaseReviewSplitGroup = {
  group_key: string;
  title: string;
  subtitle: string;
  row_count: number;
  blocked?: boolean;
  blocked_reason?: string;
  non_contiguous?: boolean;
  mixed_dates?: boolean;
  available_dates?: string[];
  has_blank_dates?: boolean;
  requires_date_selection?: boolean;
  members?: PurchaseReviewSplitMember[];
  combined?: {
    taxable_value?: number;
    cgst?: number;
    sgst?: number;
    igst?: number;
    cess?: number;
    invoice_value?: number;
  };
};

export type PurchaseReviewTaxBasisRow = {
  row_id: number;
  source_row?: number;
  invoice_number: string;
  invoice_date?: string;
  party?: string;
  document_type?: string;
  taxable_value: number;
  total_tax: number;
  tax_head_sum: number;
  variance: number;
  selected_basis?: "tax_heads" | "total_tax" | "";
};

export type PurchaseReviewSupplierGstinMappingRow = {
  books_supplier_key: string;
  books_supplier_name: string;
  candidates: Array<{ supplier_name: string; gstin: string; similarity: number }>;
  ambiguous: boolean;
  default_selected: boolean;
  gstin_issue?: string;
  source_row?: number;
  source_row_count?: number;
  source_type?: string;
};

export type PurchaseReviewState = {
  review_session_id?: string;
  review_expires_at?: string;
  review_phases?: ReviewPhaseManifest[];
  available_actions?: string[];
  requires_input?: boolean;
  allow_missing_periods?: boolean;
  missing_period_plan?: PurchaseReviewMissingPlan;
  amendment_trace_rows?: Array<{ invoice_number: string; supplier_gstin: string; supplier_name?: string; amendment_period: string; original_period: string; source: string; cross_fy: boolean }>;
  amendment_trace_action?: "trace_amendments" | "continue_untraced";
  missing_invoice_value_rows?: PurchaseReviewMissingInvoiceValueRow[];
  debit_note_sign_rows?: PurchaseReviewNegativeRow[];
  negative_rows?: PurchaseReviewNegativeRow[];
  split_groups_without_date?: PurchaseReviewSplitGroup[];
  split_groups_with_date?: PurchaseReviewSplitGroup[];
  order_options?: string[];
  default_order_choice?: string;
  missing_invoice_value_action?: string;
  missing_invoice_value_selection?: unknown;
  missing_invoice_value_row_ids?: number[];
  negative_action?: string;
  negative_selection?: unknown;
  negative_row_ids?: number[];
  debit_note_sign_action?: string;
  debit_note_sign_actions?: Record<string, "convert_to_credit_note" | "make_positive_debit_note">;
  document_sign_mode?: "tally" | "purchase_register";
  debit_note_sign_selection?: unknown;
  debit_note_sign_row_ids?: number[];
  order_choice?: string;
  split_selected_group_keys?: string[];
  grouping_selection?: unknown;
  split_include_invoice_date?: boolean;
  split_consolidate_taxable_value?: boolean;
  split_consolidate_taxes?: boolean;
  split_aggregate_invoice_value?: boolean;
  split_date_selections?: Record<string, "earliest" | "latest" | "available" | "blank">;
  split_date_default?: "" | "earliest" | "latest";
  tax_basis_rows?: PurchaseReviewTaxBasisRow[];
  tax_basis_selections?: Record<string, "tax_heads" | "total_tax">;
  tax_basis_default?: "" | "tax_heads" | "total_tax";
  tax_basis_overrides?: Record<string, "tax_heads" | "total_tax">;
  supplier_gstin_mapping_rows?: PurchaseReviewSupplierGstinMappingRow[];
  supplier_gstin_mapping_default_approvals?: Record<string, string>;
  supplier_gstin_mapping_approvals?: Record<string, string>;
  minimal_matching_required?: boolean;
  minimal_matching_enabled?: boolean;
  minimal_missing_columns?: string[];
  minimal_available_indicators?: string[];
  minimal_date_missing?: boolean;
  minimal_skipped_source_rows?: number[];
  minimal_date_tolerance_days?: number;
  minimal_amount_tolerances?: Record<string, number>;
  minimal_candidate_strategy?: "automatic" | "manual";
  minimal_manual_pairs?: Record<string, number>;
  minimal_source_origin?: "anchor" | "satellite_1";
  minimal_source_label?: string;
  duplicate_review_accepted?: boolean;
  minimal_ambiguous_groups?: Array<{
    source_row: number;
    invoice_number?: string;
    invoice_date?: string;
    candidates: Array<{
      portal_index: number;
      invoice_number?: string;
      invoice_date?: string;
      invoice_value?: number | null;
      taxable_value?: number | null;
      total_tax?: number | null;
    }>;
  }>;
};

export type ReviewPhaseManifest = {
  phase_id: "amendment_trace" | "missing_invoice_value" | "debit_note_sign" | "negative" | "grouping" | "tax_basis" | "supplier_gstin_mapping" | "minimal_candidates";
  scope: "portal" | "books" | "anchor" | "satellite";
  kind: "fixed" | "group" | "minimal";
  total_count: number;
  selectable_count: number;
  signature: string;
  predicate_counts?: Record<string, number>;
};
