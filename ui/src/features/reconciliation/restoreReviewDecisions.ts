import type { PurchaseReviewState, ReviewPhaseManifest } from "./purchaseRecoRecords";
import type { RecoProloguePhaseStatus } from "./components/purchase-reco/useRecoPrologueController";

const PHASE_DECISION_KEYS: Record<string, string[]> = {
  amendment_trace: ["amendment_trace_action"],
  missing_invoice_value: [
    "missing_invoice_value_action",
    "missing_invoice_value_selection",
    "missing_invoice_value_row_ids",
  ],
  negative: ["negative_action", "negative_selection", "negative_row_ids"],
  debit_note_sign: ["debit_note_sign_action", "debit_note_sign_selection", "debit_note_sign_row_ids", "debit_note_sign_actions"],
  supplier_gstin_mapping: ["supplier_gstin_mapping_approvals"],
  grouping: [
    "grouping_selection",
    "split_selected_group_keys",
    "split_date_default",
    "split_date_selections",
    "split_consolidate_taxable_value",
    "split_consolidate_taxes",
    "split_aggregate_invoice_value",
  ],
  tax_basis: ["tax_basis_default", "tax_basis_overrides", "tax_basis_selections"],
  minimal_candidates: ["minimal_candidate_strategy", "minimal_manual_pairs"],
};

function phaseDecisionKeys(manifest: ReviewPhaseManifest): string[] {
  const keys = PHASE_DECISION_KEYS[manifest.phase_id] ?? [];
  if (manifest.scope === "books" || manifest.scope === "portal") return keys;
  return keys.map((key) => `${manifest.scope}_${key}`);
}

function manifestKey(manifest: ReviewPhaseManifest): string {
  return `${manifest.scope}:${manifest.phase_id}`;
}

export function restoreCompatibleReviewDecisions(
  previous: PurchaseReviewState,
  prepared: PurchaseReviewState,
  phases?: Partial<Record<string, RecoProloguePhaseStatus>>,
): { reviewState: PurchaseReviewState; resetPhases: string[] } {
  const prior = new Map((previous.review_phases ?? []).map((manifest) => [manifestKey(manifest), manifest]));
  const restored: PurchaseReviewState = { ...prepared };
  const resetPhases: string[] = [];
  for (const manifest of prepared.review_phases ?? []) {
    const old = prior.get(manifestKey(manifest));
    if (!old || old.signature !== manifest.signature) {
      resetPhases.push(manifest.phase_id);
      continue;
    }
    if (phases?.[manifest.phase_id] === "pending") continue;
    for (const key of phaseDecisionKeys(manifest)) {
      const value = (previous as Record<string, unknown>)[key];
      if (value !== undefined) (restored as Record<string, unknown>)[key] = value;
    }
  }
  if (prepared.minimal_matching_required && previous.minimal_matching_required) {
    restored.minimal_date_tolerance_days = previous.minimal_date_tolerance_days ?? prepared.minimal_date_tolerance_days;
    restored.minimal_amount_tolerances = previous.minimal_amount_tolerances ?? prepared.minimal_amount_tolerances;
  }
  const restoreOrder = !phases || phases.grouping === "applied" || phases.negative === "applied";
  if (restoreOrder && previous.order_choice && !resetPhases.some((phase) => phase === "grouping" || phase === "negative")) {
    restored.order_choice = previous.order_choice;
  }
  return { reviewState: restored, resetPhases: [...new Set(resetPhases)] };
}
