import { useEffect, useMemo, useState } from "react";
import { useModuleRegistry } from "../../../../app/modules/useModuleRegistry";
import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import type { PurchaseReviewState } from "../../purchaseRecoRecords";
import {
  deserializeCompactSelection,
  emptySelection,
  serializeCompactSelection,
  type CompactSelection,
} from "./compactReviewDecisions";

export type RecoProloguePhase = "amendment_trace" | "supplier_gstin_mapping" | "missing_invoice_value" | "debit_note_sign" | "negative" | "grouping" | "tax_basis";
export type RecoPrologueStage = "checklist" | RecoProloguePhase | "complete";
export type RecoProloguePhaseStatus = "pending" | "skipped" | "applied";
export type ReviewDraft = {
  decisions: PurchaseReviewState;
  phases?: Partial<Record<RecoProloguePhase, RecoProloguePhaseStatus>>;
};

type Args = {
  config: BooksRecoUiConfig;
  reviewState: PurchaseReviewState;
  downloadMissingDisabledReason: string;
  onContinue: (reviewState: PurchaseReviewState) => Promise<void>;
  onDownloadMissing?: (reviewState: PurchaseReviewState) => Promise<void>;
  restoredPhases?: ReviewDraft["phases"];
};

export function useRecoPrologueController({
  config,
  reviewState,
  downloadMissingDisabledReason,
  onContinue,
  onDownloadMissing,
  restoredPhases,
}: Args) {
  const { hasModule } = useModuleRegistry();
  const missingPlan = reviewState.missing_period_plan;
  const hasMissingPeriods = Boolean(missingPlan?.periods?.length || missingPlan?.labels?.trim());
  const backendActions = reviewState.available_actions;
  const canImportMissing = backendActions ? backendActions.includes("import_folder") : true;
  const canProceedPartial = backendActions ? backendActions.includes("proceed") : true;
  const canDownloadMissing = backendActions
    ? backendActions.includes("download_missing")
    : hasModule("download-pw") && (config.missingDownloadReturnType === "GSTR2B" || hasModule("download-api"));
  const missingInvoiceValueRows = reviewState.missing_invoice_value_rows ?? [];
  const debitNoteSignRows = reviewState.debit_note_sign_rows ?? [];
  const negativeRows = reviewState.negative_rows ?? [];
  const splitGroups = reviewState.split_groups_without_date ?? [];
  const taxBasisRows = reviewState.tax_basis_rows ?? [];
  const supplierGstinMappingRows = reviewState.supplier_gstin_mapping_rows ?? [];
  const reviewSessionId = reviewState.review_session_id ?? "";
  const manifests = reviewState.review_phases ?? [];
  const phaseManifest = (phase: RecoProloguePhase) => manifests.find(
    (item) => item.phase_id === phase && item.scope === (phase === "amendment_trace" ? "portal" : "books"),
  );
  const phaseCount = (phase: RecoProloguePhase) => phaseManifest(phase)?.total_count ?? (
    phase === "grouping" ? splitGroups.length
      : phase === "debit_note_sign" ? debitNoteSignRows.length
        : phase === "negative" ? negativeRows.length
        : phase === "missing_invoice_value" ? missingInvoiceValueRows.length
          : phase === "tax_basis" ? taxBasisRows.length
            : phase === "supplier_gstin_mapping" ? supplierGstinMappingRows.length : 0
  );
  const phases = useMemo<RecoProloguePhase[]>(() => {
    const next: RecoProloguePhase[] = [];
    if (phaseCount("amendment_trace") > 0) next.push("amendment_trace");
    if (phaseCount("supplier_gstin_mapping") > 0) next.push("supplier_gstin_mapping");
    if (phaseCount("debit_note_sign") > 0) next.push("debit_note_sign");
    if (phaseCount("grouping") > 0) next.push("grouping");
    if (phaseCount("negative") > 0) next.push("negative");
    if (phaseCount("missing_invoice_value") > 0) next.push("missing_invoice_value");
    if (phaseCount("tax_basis") > 0) next.push("tax_basis");
    return next;
  }, [manifests, debitNoteSignRows.length, missingInvoiceValueRows.length, negativeRows.length, splitGroups.length, taxBasisRows.length, supplierGstinMappingRows.length]);
  const [stage, setStage] = useState<RecoPrologueStage>(
    phases.length && phases.every((phase) => restoredPhases?.[phase] && restoredPhases[phase] !== "pending")
      ? "complete" : "checklist",
  );
  const [missingAction, setMissingAction] = useState<"download_missing" | "continue_partial">(
    reviewState.allow_missing_periods || downloadMissingDisabledReason || !canDownloadMissing
      ? "continue_partial"
      : "download_missing",
  );
  const [orderChoice, setOrderChoice] = useState(
    reviewState.order_choice || reviewState.default_order_choice || "split_first",
  );
  const [phaseStatuses, setPhaseStatuses] = useState<Record<RecoProloguePhase, RecoProloguePhaseStatus>>({
    amendment_trace: "pending",
    supplier_gstin_mapping: "pending",
    missing_invoice_value: "pending",
    debit_note_sign: "pending",
    negative: "pending",
    grouping: "pending",
    tax_basis: "pending",
    ...restoredPhases,
  });
  const [amendmentTraceAction, setAmendmentTraceAction] = useState<"trace_amendments" | "continue_untraced">(
    reviewState.amendment_trace_action ?? "continue_untraced",
  );
  const [supplierGstinMappingApprovals, setSupplierGstinMappingApprovals] = useState<Record<string, string>>(
    reviewState.supplier_gstin_mapping_approvals ?? reviewState.supplier_gstin_mapping_default_approvals ?? {},
  );
  const [selectedMissingInvoiceValueRowIds, setSelectedMissingInvoiceValueRowIds] = useState<number[]>(
    Array.isArray(reviewState.missing_invoice_value_row_ids) ? [...reviewState.missing_invoice_value_row_ids] : [],
  );
  const [selectedRowIds, setSelectedRowIds] = useState<number[]>(
    Array.isArray(reviewState.negative_row_ids) ? [...reviewState.negative_row_ids] : [],
  );
  const [selectedDebitNoteRowIds, setSelectedDebitNoteRowIds] = useState<number[]>(
    Array.isArray(reviewState.debit_note_sign_row_ids) ? [...reviewState.debit_note_sign_row_ids] : [],
  );
  const [debitNoteSignActions, setDebitNoteSignActions] = useState<Record<string, "convert_to_credit_note" | "make_positive_debit_note">>(
    reviewState.debit_note_sign_actions ?? Object.fromEntries(debitNoteSignRows.map((row) => [String(row.row_id), "make_positive_debit_note"])),
  );
  const [selectedGroupKeys, setSelectedGroupKeys] = useState<string[]>(
    Array.isArray(reviewState.split_selected_group_keys) ? [...reviewState.split_selected_group_keys] : [],
  );
  const [dateSelections, setDateSelections] = useState<
    Record<string, "earliest" | "latest" | "available" | "blank">
  >(reviewState.split_date_selections ?? {});
  const [actionError, setActionError] = useState("");
  const [consolidateTaxableValue, setConsolidateTaxableValue] = useState(
    reviewState.split_consolidate_taxable_value ?? true,
  );
  const [consolidateTaxes, setConsolidateTaxes] = useState(reviewState.split_consolidate_taxes ?? true);
  const [aggregateInvoiceValue, setAggregateInvoiceValue] = useState(
    reviewState.split_aggregate_invoice_value ?? false,
  );
  const [taxBasisSelections, setTaxBasisSelections] = useState<
    Record<string, "tax_heads" | "total_tax">
  >(reviewState.tax_basis_selections ?? {});
  const [pagedSelections, setPagedSelections] = useState<
    Record<"missing_invoice_value" | "debit_note_sign" | "negative" | "grouping", CompactSelection>
  >({
    missing_invoice_value: deserializeCompactSelection(reviewState.missing_invoice_value_selection),
    debit_note_sign: deserializeCompactSelection(reviewState.debit_note_sign_selection),
    negative: deserializeCompactSelection(reviewState.negative_selection),
    grouping: reviewState.grouping_selection === undefined
      ? { ...emptySelection(), mode: "predicate", predicate: "same_date_and_invoice_value" }
      : deserializeCompactSelection(reviewState.grouping_selection),
  });
  const [taxBasisDefault, setTaxBasisDefault] = useState<"" | "tax_heads" | "total_tax">(
    reviewState.tax_basis_default ?? "",
  );
  const [taxBasisOverrides, setTaxBasisOverrides] = useState<Record<string, "tax_heads" | "total_tax">>(
    reviewState.tax_basis_overrides ?? {},
  );
  const [dateDefault, setDateDefault] = useState<"" | "earliest" | "latest">(
    reviewState.split_date_default ?? "",
  );
  const [expiryMinutes, setExpiryMinutes] = useState<number | null>(null);
  useEffect(() => {
    if (!reviewState.review_expires_at) return;
    const update = () => {
      const remaining = new Date(reviewState.review_expires_at ?? "").getTime() - Date.now();
      setExpiryMinutes(Math.max(0, Math.ceil(remaining / 60_000)));
    };
    update();
    const handle = window.setInterval(update, 30_000);
    return () => window.clearInterval(handle);
  }, [reviewState.review_expires_at]);
  const expiryWarning = expiryMinutes !== null && expiryMinutes <= 10
    ? `This review session expires in ${expiryMinutes <= 1 ? "about 1 minute" : `${expiryMinutes} minutes`}.`
    : "";
  const activePhaseCount = phases.length;
  const phaseOrder = useMemo<RecoProloguePhase[]>(() => {
    const core: RecoProloguePhase[] = orderChoice === "negative_first"
      ? ["debit_note_sign", "negative", "grouping"]
      : ["debit_note_sign", "grouping", "negative"];
    const next = core.filter((phase) => phases.includes(phase));
    if (phases.includes("supplier_gstin_mapping")) next.unshift("supplier_gstin_mapping");
    if (phases.includes("amendment_trace")) next.unshift("amendment_trace");
    if (phases.includes("missing_invoice_value")) next.push("missing_invoice_value");
    if (phases.includes("tax_basis")) next.push("tax_basis");
    return next;
  }, [activePhaseCount, orderChoice, phases]);
  const primaryActionLabel = hasMissingPeriods && missingAction === "download_missing"
    ? "Download Missing >"
    : "Run Reco >";

  function buildNextReviewState(
    statuses: Record<RecoProloguePhase, RecoProloguePhaseStatus> = phaseStatuses,
    isDraft = false,
  ): PurchaseReviewState {
    const phaseSelection = (phase: keyof typeof pagedSelections) =>
      isDraft && statuses[phase] === "pending" ? undefined
        : serializeCompactSelection(statuses[phase] === "applied" ? pagedSelections[phase] : emptySelection());
    return {
      ...reviewState,
      allow_missing_periods: hasMissingPeriods ? missingAction === "continue_partial" : false,
      missing_period_plan: hasMissingPeriods ? reviewState.missing_period_plan : undefined,
      amendment_trace_action: statuses.amendment_trace === "applied" ? amendmentTraceAction : "continue_untraced",
      missing_invoice_value_action: statuses.missing_invoice_value === "applied" ? "compute" : "keep",
      missing_invoice_value_row_ids: statuses.missing_invoice_value === "applied"
        ? selectedMissingInvoiceValueRowIds
        : [],
      debit_note_sign_action: statuses.debit_note_sign === "applied" ? config.noteSignPhase.action : "keep",
      debit_note_sign_row_ids: statuses.debit_note_sign === "applied" ? selectedDebitNoteRowIds : [],
      debit_note_sign_actions: statuses.debit_note_sign === "applied" && reviewState.document_sign_mode === "purchase_register" ? debitNoteSignActions : {},
      negative_action: statuses.negative === "applied" ? "mark_credit_notes" : "keep",
      negative_row_ids: statuses.negative === "applied" ? selectedRowIds : [],
      order_choice: orderChoice,
      split_selected_group_keys: statuses.grouping === "applied" ? selectedGroupKeys : [],
      split_include_invoice_date: false,
      split_date_selections: statuses.grouping === "applied" ? dateSelections : {},
      split_consolidate_taxable_value: consolidateTaxableValue,
      split_consolidate_taxes: consolidateTaxes,
      split_aggregate_invoice_value: aggregateInvoiceValue,
      tax_basis_selections: statuses.tax_basis === "applied" ? taxBasisSelections : {},
      supplier_gstin_mapping_approvals: statuses.supplier_gstin_mapping === "applied" ? supplierGstinMappingApprovals : {},
      ...(reviewSessionId ? {
        review_session_id: reviewSessionId,
        missing_invoice_value_selection: phaseSelection("missing_invoice_value"),
        debit_note_sign_selection: phaseSelection("debit_note_sign"),
        negative_selection: phaseSelection("negative"),
        grouping_selection: phaseSelection("grouping"),
        tax_basis_default: statuses.tax_basis === "applied" ? taxBasisDefault : "",
        tax_basis_overrides: statuses.tax_basis === "applied" ? taxBasisOverrides : {},
        split_date_default: dateDefault,
      } : {}),
    };
  }

  async function submitAndClose(
    skipCompleteScreen = false,
    statuses: Record<RecoProloguePhase, RecoProloguePhaseStatus> = phaseStatuses,
  ) {
    setActionError("");
    try {
      const hasAnyAction = Object.values(statuses).includes("applied");
      if (skipCompleteScreen || !hasAnyAction) {
        const nextReviewState = buildNextReviewState(statuses);
        if (hasMissingPeriods && missingAction === "download_missing") {
          await onDownloadMissing?.(nextReviewState);
          return;
        }
        await onContinue(nextReviewState);
        return;
      }
      setStage("complete");
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not continue.");
    }
  }

  function startPhase(phase: RecoProloguePhase) {
    if (phase === "negative" && activePhaseCount > 1) setOrderChoice("negative_first");
    if (phase === "grouping" && activePhaseCount > 1) setOrderChoice("split_first");
    setStage(phase);
  }

  async function finishPhase(phase: RecoProloguePhase, status: RecoProloguePhaseStatus) {
    const nextStatuses = { ...phaseStatuses, [phase]: status };
    setPhaseStatuses(nextStatuses);
    const nextPhase = phaseOrder.find(
      (candidate) => candidate !== phase && phases.includes(candidate) && nextStatuses[candidate] === "pending",
    );
    if (nextPhase) {
      setStage(nextPhase);
      return;
    }
    await submitAndClose(phases.every((candidate) => nextStatuses[candidate] === "skipped"), nextStatuses);
  }

  const currentPhaseIndex = stage === "checklist" || stage === "complete"
    ? 0
    : Math.max(phaseOrder.indexOf(stage) + 1, 1);

  return {
    reviewDraft: () => ({ decisions: buildNextReviewState(phaseStatuses, true), phases: phaseStatuses }),
    actionError, activePhaseCount, aggregateInvoiceValue, amendmentTraceAction, canDownloadMissing, canImportMissing,
    canProceedPartial, consolidateTaxableValue, consolidateTaxes, currentPhaseIndex, dateDefault,
    dateSelections, expiryWarning, finishPhase, hasMissingPeriods, manifests, missingAction, missingInvoiceValueRows,
    debitNoteSignRows, debitNoteSignActions, missingPlan, negativeRows, pagedSelections, phaseCount, phaseManifest, phaseStatuses,
    primaryActionLabel, reviewSessionId, selectedGroupKeys, selectedMissingInvoiceValueRowIds,
    selectedDebitNoteRowIds, selectedRowIds, setAggregateInvoiceValue, setConsolidateTaxableValue, setConsolidateTaxes,
    setAmendmentTraceAction, setDateDefault, setDateSelections, setDebitNoteSignActions, setMissingAction, setPagedSelections, setSelectedDebitNoteRowIds, setSelectedGroupKeys,
    setSelectedMissingInvoiceValueRowIds, setSelectedRowIds, setStage, setTaxBasisDefault,
    setTaxBasisOverrides, setTaxBasisSelections, splitGroups, stage, startPhase, submitAndClose,
    supplierGstinMappingApprovals, supplierGstinMappingRows, setSupplierGstinMappingApprovals,
    taxBasisDefault, taxBasisOverrides, taxBasisRows, taxBasisSelections,
  };
}
