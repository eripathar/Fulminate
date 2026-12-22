import { WorkflowWaitingContext, WorkflowWaitingStatus } from "../../../../shared/components/WorkflowWaitingStatus";
import { Check } from "lucide-react";
import { useModalAccessibility } from "../../../../shared/hooks/useModalAccessibility";
import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import type { PurchaseReviewState } from "../../purchaseRecoRecords";
import {
  allSelection,
  compactSelectedCount,
  emptySelection,
  toggleCompactSelection,
} from "./compactReviewDecisions";
import { DebitNoteDirectionPhaseModal, GroupingPhaseModal, MissingInvoiceValuePhaseModal, NegativePhaseModal } from "./PurchaseRecoProloguePhases";
import { MinimalMatchingPhaseModal } from "./MinimalMatchingPhaseModal";
import { PagedGroupingPhaseModal } from "./PagedGroupingPhaseModal";
import { PagedInvoicePhaseModal, PagedTaxBasisPhaseModal } from "./PagedReviewPhases";
import { RecoPrologueChecklist } from "./RecoPrologueChecklist";
import { TaxBasisPhaseModal } from "./TaxBasisPhaseModal";
import { SupplierGstinMappingPhaseModal } from "./SupplierGstinMappingPhaseModal";
import { AmendmentTracePhaseModal } from "./AmendmentTracePhaseModal";
import { useRecoPrologueController, type ReviewDraft } from "./useRecoPrologueController";
import { ReviewPresentationContext } from "./PurchaseRecoModal";

type Props = {
  config: BooksRecoUiConfig;
  reviewState: PurchaseReviewState;
  isBusy: boolean;
  onClose: () => void;
  onContinue: (reviewState: PurchaseReviewState) => Promise<void>;
  onDownloadMissing?: (reviewState: PurchaseReviewState) => Promise<void>;
  onImportMissingFolder?: (draft: ReviewDraft) => Promise<void>;
  onImportTraceFiles?: (draft: ReviewDraft) => Promise<void>;
  restoredPhases?: ReviewDraft["phases"];
  error?: string;
  suspended?: boolean;
  importMissingLabel?: string;
  enableMinimalMissingRecovery?: boolean;
  downloadMissingDisabledReason?: string;
};

const phaseText = (current: number, total: number) => `Phase ${current} of ${total}`;

export function PurchaseRecoPrologueModal(props: Props) {
  return <WorkflowWaitingContext.Provider value={!props.isBusy}>
    <ReviewPresentationContext.Provider value={{ error: props.error ?? "", suspended: Boolean(props.suspended) }}>
      <div hidden={props.suspended}><PurchaseRecoPrologueContent {...props} /></div>
    </ReviewPresentationContext.Provider>
  </WorkflowWaitingContext.Provider>;
}

function PurchaseRecoPrologueContent({
  config,
  reviewState,
  isBusy,
  onClose,
  onContinue,
  onDownloadMissing,
  onImportMissingFolder,
  onImportTraceFiles,
  importMissingLabel,
  enableMinimalMissingRecovery,
  restoredPhases, error, suspended,
  downloadMissingDisabledReason = "",
}: Props) {
  const control = useRecoPrologueController({
    config,
    reviewState,
    downloadMissingDisabledReason,
    onContinue,
    onDownloadMissing,
    restoredPhases,
  });
  const {
    actionError, activePhaseCount, aggregateInvoiceValue, amendmentTraceAction, canDownloadMissing, canImportMissing,
    canProceedPartial, consolidateTaxableValue, consolidateTaxes, currentPhaseIndex, dateDefault,
    dateSelections, expiryWarning, finishPhase, hasMissingPeriods, missingAction,
    debitNoteSignRows, missingInvoiceValueRows, missingPlan, negativeRows, pagedSelections, phaseCount,
    phaseManifest, phaseStatuses, primaryActionLabel, reviewSessionId, selectedGroupKeys,
    selectedDebitNoteRowIds, selectedMissingInvoiceValueRowIds, selectedRowIds, splitGroups, stage, taxBasisDefault,
    taxBasisOverrides, taxBasisRows, taxBasisSelections,
    supplierGstinMappingApprovals, supplierGstinMappingRows, setSupplierGstinMappingApprovals, setAmendmentTraceAction,
  } = control;
  const completeModalRef = useModalAccessibility<HTMLElement>({
    onClose: () => {
      if (!isBusy) onClose();
    },
    closeOnEscape: !isBusy,
    enabled: !suspended && !reviewState.minimal_matching_required && stage === "complete",
  });
  const importMissing = onImportMissingFolder ? () => onImportMissingFolder(control.reviewDraft()) : undefined;

  if (reviewState.minimal_matching_required) {
    const missingReturns = enableMinimalMissingRecovery && hasMissingPeriods ? {
      label: importMissingLabel,
      onImport: canImportMissing && onImportMissingFolder ? (decisions: PurchaseReviewState) => onImportMissingFolder({ decisions }) : undefined,
      canProceedPartial,
    } : undefined;
    return <MinimalMatchingPhaseModal reviewState={reviewState} isBusy={isBusy} onClose={onClose}
      onContinue={onContinue} missingReturns={missingReturns} />;
  }

  if (stage === "amendment_trace") {
    const manifest = phaseManifest("amendment_trace");
    if (manifest && reviewSessionId) {
      return <AmendmentTracePhaseModal sessionId={reviewSessionId} manifest={manifest} isBusy={isBusy}
        onClose={onClose} onBack={() => control.setStage("checklist")}
        onImportFiles={onImportTraceFiles ? () => onImportTraceFiles(control.reviewDraft()) : undefined}
        onChoose={(action) => { setAmendmentTraceAction(action); void finishPhase("amendment_trace", "applied"); }} />;
    }
  }

  if (stage === "supplier_gstin_mapping") {
    const manifest = phaseManifest("supplier_gstin_mapping");
    if (manifest && reviewSessionId) {
      return <SupplierGstinMappingPhaseModal
        sessionId={reviewSessionId} manifest={manifest}
        phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))}
        approvals={supplierGstinMappingApprovals}
        defaults={reviewState.supplier_gstin_mapping_default_approvals ?? {}}
        isBusy={isBusy} onClose={onClose} onBack={() => control.setStage("checklist")}
        onSkip={() => void finishPhase("supplier_gstin_mapping", "skipped")}
        onApprovalsChange={setSupplierGstinMappingApprovals}
        onApply={() => void finishPhase("supplier_gstin_mapping", "applied")}
      />;
    }
  }

  if (stage === "tax_basis") {
    const manifest = phaseManifest("tax_basis");
    if (manifest && reviewSessionId) {
      return <PagedTaxBasisPhaseModal
        sessionId={reviewSessionId}
        manifest={manifest}
        defaultBasis={taxBasisDefault}
        overrides={taxBasisOverrides}
        isBusy={isBusy}
        onClose={onClose}
        onBack={() => control.setStage("checklist")}
        onDefault={(basis) => {
          control.setTaxBasisDefault(basis);
          control.setTaxBasisOverrides({});
        }}
        onChange={(key, basis) => control.setTaxBasisOverrides((current) => ({ ...current, [key]: basis }))}
        onApply={() => void finishPhase("tax_basis", "applied")}
      />;
    }
    return <TaxBasisPhaseModal
      rows={taxBasisRows}
      selections={taxBasisSelections}
      isBusy={isBusy}
      onClose={onClose}
      onBack={() => control.setStage("checklist")}
      onChange={(rowId, basis) => control.setTaxBasisSelections((current) => ({ ...current, [String(rowId)]: basis }))}
      onApplyAll={(basis) => control.setTaxBasisSelections(Object.fromEntries(taxBasisRows.map((row) => [String(row.row_id), basis])))}
      onClearAll={() => control.setTaxBasisSelections({})}
      onApply={() => void finishPhase("tax_basis", "applied")}
    />;
  }

  if (stage === "complete") {
    const selectedCount = (phase: "missing_invoice_value" | "debit_note_sign" | "negative" | "grouping") => {
      if (!reviewSessionId) {
        return phase === "missing_invoice_value" ? selectedMissingInvoiceValueRowIds.length
          : phase === "debit_note_sign" ? selectedDebitNoteRowIds.length
            : phase === "negative" ? selectedRowIds.length
              : selectedGroupKeys.length;
      }
      const manifest = phaseManifest(phase);
      const selection = pagedSelections[phase];
      const total = selection.mode === "predicate" && selection.predicate
        ? Number(manifest?.predicate_counts?.[selection.predicate] ?? 0)
        : manifest?.selectable_count ?? 0;
      return selection.mode === "predicate"
        ? Math.max(0, total - selection.exclude.size + selection.include.size)
        : compactSelectedCount(selection, total);
    };
    const taxBasisCount = reviewSessionId
      ? taxBasisDefault ? phaseCount("tax_basis") : Object.keys(taxBasisOverrides).length
      : Object.keys(taxBasisSelections).length;
    const summary = [
      phaseStatuses.missing_invoice_value === "applied" && selectedCount("missing_invoice_value") ? { label: "Invoice values computed", count: selectedCount("missing_invoice_value") } : null,
      phaseStatuses.debit_note_sign === "applied" && selectedCount("debit_note_sign") ? { label: config.noteSignPhase.completedLabel, count: selectedCount("debit_note_sign") } : null,
      phaseStatuses.negative === "applied" && selectedCount("negative") ? { label: "Rows marked as CDN", count: selectedCount("negative") } : null,
      phaseStatuses.grouping === "applied" && selectedCount("grouping") ? { label: "Invoice groups consolidated", count: selectedCount("grouping") } : null,
      phaseStatuses.tax_basis === "applied" && taxBasisCount ? { label: "Tax basis applied", count: taxBasisCount, unit: "rows" } : null,
      phaseStatuses.supplier_gstin_mapping === "applied" && Object.keys(supplierGstinMappingApprovals).length ? { label: "Supplier GSTIN mappings confirmed", count: Object.keys(supplierGstinMappingApprovals).length, unit: "mappings" } : null,
    ].filter((item): item is { label: string; count: number; unit?: string } => item !== null);
    return <div className="purchase-status-backdrop" role="presentation">
      <section ref={completeModalRef} className="purchase-status-card purchase-prologue-complete" role="dialog" aria-modal="true" aria-label="Prologue Complete" tabIndex={-1}>
        <div className="purchase-prologue-complete__badge"><Check size={34} strokeWidth={3.25} aria-hidden="true" /></div>
        <h2>Prologue Complete</h2>
        <WorkflowWaitingStatus />
        {summary.length ? <div className="purchase-prologue-complete__summary" aria-label="Completed prologue steps">
          {summary.map((item) => <div key={item.label} className="purchase-prologue-complete__summary-row">
            <Check size={16} strokeWidth={2.5} aria-hidden="true" />
            <span>{item.label}</span>
            <strong>{item.count.toLocaleString("en-IN")} {item.count === 1 ? item.unit?.replace(/s$/, "") ?? "row" : item.unit ?? "rows"}</strong>
          </div>)}
        </div> : null}
        {error || actionError ? <p className="purchase-inline-error" role="alert">{error || actionError}</p> : null}
        <div className="purchase-status-actions"><button type="button" className="purchase-button purchase-button--primary" onClick={() => void control.submitAndClose(true)} disabled={isBusy}>{primaryActionLabel}</button></div>
      </section>
    </div>;
  }

  if (stage === "missing_invoice_value") {
    const manifest = phaseManifest("missing_invoice_value");
    if (manifest && reviewSessionId) {
      return <PagedInvoicePhaseModal
        sessionId={reviewSessionId} manifest={manifest} selection={pagedSelections.missing_invoice_value}
        phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))} isBusy={isBusy}
        title="Invoice values missing" applyLabel="Compute Invoice Values" onClose={onClose}
        onBack={() => control.setStage("checklist")} onSkip={() => void finishPhase("missing_invoice_value", "skipped")}
        onToggle={(key) => control.setPagedSelections((current) => ({ ...current, missing_invoice_value: toggleCompactSelection(current.missing_invoice_value, key) }))}
        onSelectAll={() => control.setPagedSelections((current) => ({ ...current, missing_invoice_value: allSelection() }))}
        onClearAll={() => control.setPagedSelections((current) => ({ ...current, missing_invoice_value: emptySelection() }))}
        onApply={() => void finishPhase("missing_invoice_value", "applied")}
      />;
    }
    return <MissingInvoiceValuePhaseModal
      rows={missingInvoiceValueRows} selectedRowIds={selectedMissingInvoiceValueRowIds}
      phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))} isBusy={isBusy}
      onClose={onClose} onBack={() => control.setStage("checklist")}
      onSkip={() => void finishPhase("missing_invoice_value", "skipped")}
      onToggleRow={(rowId) => control.setSelectedMissingInvoiceValueRowIds((current) => current.includes(rowId) ? current.filter((item) => item !== rowId) : [...current, rowId])}
      onSelectAll={() => control.setSelectedMissingInvoiceValueRowIds(missingInvoiceValueRows.map((row) => row.row_id))}
      onClearAll={() => control.setSelectedMissingInvoiceValueRowIds([])}
      onApply={() => void finishPhase("missing_invoice_value", "applied")}
    />;
  }

  if (stage === "negative") {
    const manifest = phaseManifest("negative");
    if (manifest && reviewSessionId) {
      return <PagedInvoicePhaseModal
        sessionId={reviewSessionId} manifest={manifest} selection={pagedSelections.negative}
        phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))} isBusy={isBusy}
        title="Negative Rows" applyLabel="Mark selected as CDN" onClose={onClose}
        onBack={() => control.setStage("checklist")} onSkip={() => void finishPhase("negative", "skipped")}
        onToggle={(key) => control.setPagedSelections((current) => ({ ...current, negative: toggleCompactSelection(current.negative, key) }))}
        onSelectAll={() => control.setPagedSelections((current) => ({ ...current, negative: allSelection() }))}
        onClearAll={() => control.setPagedSelections((current) => ({ ...current, negative: emptySelection() }))}
        onApply={() => void finishPhase("negative", "applied")}
      />;
    }
    return <NegativePhaseModal
      rows={negativeRows} selectedRowIds={selectedRowIds}
      phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))} isBusy={isBusy}
      title="Negative Rows" subtitle="Review negative values and mark selected rows as credit notes when needed." applyLabel="Mark selected as CDN"
      onClose={onClose} onBack={() => control.setStage("checklist")} onSkip={() => void finishPhase("negative", "skipped")}
      onToggleRow={(rowId) => control.setSelectedRowIds((current) => current.includes(rowId) ? current.filter((item) => item !== rowId) : [...current, rowId])}
      onSelectAll={() => control.setSelectedRowIds(negativeRows.map((row) => row.row_id))}
      onClearAll={() => control.setSelectedRowIds([])}
      onApply={() => void finishPhase("negative", "applied")}
    />;
  }

  if (stage === "debit_note_sign") {
    if (reviewState.document_sign_mode === "purchase_register") {
      return <DebitNoteDirectionPhaseModal rows={debitNoteSignRows} actions={control.debitNoteSignActions}
        phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))} isBusy={isBusy} onClose={onClose}
        onBack={() => control.setStage("checklist")} onSkip={() => void finishPhase("debit_note_sign", "skipped")}
        onAction={(rowId, action) => control.setDebitNoteSignActions((current) => ({ ...current, [String(rowId)]: action }))}
        onApply={() => void finishPhase("debit_note_sign", "applied")} />;
    }
    const manifest = phaseManifest("debit_note_sign");
    if (manifest && reviewSessionId) {
      return <PagedInvoicePhaseModal
        sessionId={reviewSessionId} manifest={manifest} selection={pagedSelections.debit_note_sign}
        phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))} isBusy={isBusy}
        title={reviewState.document_sign_mode === "tally" ? "Tally note direction review" : config.noteSignPhase.title}
        subtitle={reviewState.document_sign_mode === "tally" ? "Confirm selected books-side debit notes as supplier/2B-side credit notes, and books-side credit notes as supplier/2B-side debit notes." : config.noteSignPhase.subtitle}
        applyLabel={reviewState.document_sign_mode === "tally" ? "Confirm selected note mappings" : config.noteSignPhase.applyLabel} onClose={onClose}
        onBack={() => control.setStage("checklist")} onSkip={() => void finishPhase("debit_note_sign", "skipped")}
        onToggle={(key) => control.setPagedSelections((current) => ({ ...current, debit_note_sign: toggleCompactSelection(current.debit_note_sign, key) }))}
        onSelectAll={() => control.setPagedSelections((current) => ({ ...current, debit_note_sign: allSelection() }))}
        onClearAll={() => control.setPagedSelections((current) => ({ ...current, debit_note_sign: emptySelection() }))}
        onApply={() => void finishPhase("debit_note_sign", "applied")}
      />;
    }
    return <NegativePhaseModal
      rows={debitNoteSignRows} selectedRowIds={selectedDebitNoteRowIds}
      phaseLabel={phaseText(currentPhaseIndex, Math.max(activePhaseCount, 1))} isBusy={isBusy}
      title={reviewState.document_sign_mode === "tally" ? "Tally note direction review" : config.noteSignPhase.title}
      subtitle={reviewState.document_sign_mode === "tally" ? "Confirm selected books-side debit notes as supplier/2B-side credit notes, and books-side credit notes as supplier/2B-side debit notes." : config.noteSignPhase.subtitle}
      applyLabel={reviewState.document_sign_mode === "tally" ? "Confirm selected note mappings" : config.noteSignPhase.applyLabel}
      onClose={onClose} onBack={() => control.setStage("checklist")} onSkip={() => void finishPhase("debit_note_sign", "skipped")}
      onToggleRow={(rowId) => control.setSelectedDebitNoteRowIds((current) => current.includes(rowId) ? current.filter((item) => item !== rowId) : [...current, rowId])}
      onSelectAll={() => control.setSelectedDebitNoteRowIds(debitNoteSignRows.map((row) => row.row_id))}
      onClearAll={() => control.setSelectedDebitNoteRowIds([])}
      onApply={() => void finishPhase("debit_note_sign", "applied")}
    />;
  }

  if (stage === "grouping") {
    const manifest = phaseManifest("grouping");
    if (manifest && reviewSessionId) {
      return <PagedGroupingPhaseModal
        sessionId={reviewSessionId} manifest={manifest} selection={pagedSelections.grouping}
        applyDefaultSelection={false}
        consolidateTaxableValue={consolidateTaxableValue} consolidateTaxes={consolidateTaxes}
        aggregateInvoiceValue={aggregateInvoiceValue} dateDefault={dateDefault} dateSelections={dateSelections}
        isBusy={isBusy} onClose={onClose} onBack={() => control.setStage("checklist")}
        onSkip={() => void finishPhase("grouping", "skipped")}
        onToggle={(key, predicateMatch) => control.setPagedSelections((current) => ({ ...current, grouping: toggleCompactSelection(current.grouping, key, predicateMatch) }))}
        onSelectPredicate={(predicate) => control.setPagedSelections((current) => ({ ...current, grouping: { mode: "predicate", predicate, include: new Set(), exclude: new Set() } }))}
        onSelectAll={() => control.setPagedSelections((current) => ({ ...current, grouping: allSelection() }))}
        onClearAll={() => control.setPagedSelections((current) => ({ ...current, grouping: emptySelection() }))}
        onToggleTaxableValue={control.setConsolidateTaxableValue} onToggleTaxes={control.setConsolidateTaxes}
        onToggleInvoiceValue={control.setAggregateInvoiceValue} onDateDefault={control.setDateDefault}
        onDateSelection={(key, selection) => control.setDateSelections((current) => ({ ...current, [key]: selection }))}
        onApply={() => void finishPhase("grouping", "applied")}
      />;
    }
    const canMerge = selectedGroupKeys.length > 0
      && (consolidateTaxableValue || consolidateTaxes || aggregateInvoiceValue)
      && selectedGroupKeys.every((key) => !splitGroups.find((group) => group.group_key === key)?.requires_date_selection || Boolean(dateSelections[key]));
    return <GroupingPhaseModal
      groups={splitGroups} selectedGroupKeys={selectedGroupKeys} consolidateTaxableValue={consolidateTaxableValue}
      consolidateTaxes={consolidateTaxes} aggregateInvoiceValue={aggregateInvoiceValue} dateSelections={dateSelections}
      canMerge={canMerge} isBusy={isBusy} onClose={onClose} onBack={() => control.setStage("checklist")}
      onSkip={() => void finishPhase("grouping", "skipped")}
      onToggleGroup={(key) => control.setSelectedGroupKeys((current) => current.includes(key) ? current.filter((item) => item !== key) : [...current, key])}
      onSetSelectedGroupKeys={control.setSelectedGroupKeys}
      onSelectAll={() => control.setSelectedGroupKeys(splitGroups.filter((group) => !group.blocked).map((group) => group.group_key))}
      onClearAll={() => control.setSelectedGroupKeys([])}
      onToggleTaxableValue={control.setConsolidateTaxableValue} onToggleTaxes={control.setConsolidateTaxes}
      onToggleInvoiceValue={control.setAggregateInvoiceValue}
      onDateSelection={(key, selection) => control.setDateSelections((current) => ({ ...current, [key]: selection }))}
      onApplyDateSelectionToAll={(selection) => control.setDateSelections((current) => {
        const next = { ...current };
        selectedGroupKeys.forEach((key) => {
          const group = splitGroups.find((item) => item.group_key === key);
          if (group?.requires_date_selection) next[key] = (group.available_dates?.length ?? 0) > 1 ? selection : "available";
        });
        return next;
      })}
      onApply={() => void finishPhase("grouping", "applied")}
    />;
  }

  return <RecoPrologueChecklist
    config={config} activePhaseCount={activePhaseCount} actionError={actionError}
    canDownloadMissing={canDownloadMissing} canImportMissing={canImportMissing}
    canProceedPartial={canProceedPartial} downloadMissingDisabledReason={downloadMissingDisabledReason}
    expiryWarning={expiryWarning} hasMissingPeriods={hasMissingPeriods} isBusy={isBusy}
    missingAction={missingAction} missingPlan={missingPlan} phaseCount={phaseCount}
    phaseStatuses={phaseStatuses} primaryActionLabel={primaryActionLabel} onClose={onClose}
    onImportMissingFolder={importMissing} importMissingLabel={importMissingLabel} onSetMissingAction={control.setMissingAction}
    onStartPhase={control.startPhase} onSubmit={() => void control.submitAndClose(true)}
  />;
}
