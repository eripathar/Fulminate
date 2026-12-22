import { WorkflowWaitingContext } from "../../../../shared/components/WorkflowWaitingStatus";
import { useMemo, useState } from "react";
import { GroupingPhaseModal } from "../purchase-reco/GroupingPhaseModal";
import { TaxBasisPhaseModal } from "../purchase-reco/TaxBasisPhaseModal";
import { MinimalMatchingPhaseModal } from "../purchase-reco/MinimalMatchingPhaseModal";
import type { PurchaseReviewSplitGroup, PurchaseReviewTaxBasisRow, PurchaseReviewState } from "../../purchaseRecoRecords";
import { PagedGroupingPhaseModal } from "../purchase-reco/PagedGroupingPhaseModal";
import { PagedInvoicePhaseModal, PagedTaxBasisPhaseModal } from "../purchase-reco/PagedReviewPhases";
import {
  allSelection,
  deserializeCompactSelection,
  emptySelection,
  toggleCompactSelection,
  serializeCompactSelection,
  type CompactSelection,
} from "../purchase-reco/compactReviewDecisions";

type Props = {
  reviewState: Record<string, any>;
  anchorLabel: string;
  satelliteLabel: string;
  isBusy?: boolean;
  onClose: () => void;
  onComplete: (state: Record<string, unknown>) => void;
};

type Source = "anchor" | "satellite";
type Phase = { kind: "grouping" | "tax" | "missing"; source: Source } | { kind: "minimal" };

export function RandomDuplicateReviewModal(props: Props) {
  return <WorkflowWaitingContext.Provider value={!props.isBusy}><RandomDuplicateReviewContent {...props} /></WorkflowWaitingContext.Provider>;
}

function RandomDuplicateReviewContent({ reviewState, anchorLabel, satelliteLabel, isBusy = false, onClose, onComplete }: Props) {
  const phases = useMemo<Phase[]>(() => {
    const result: Phase[] = [];
    for (const source of ["anchor", "satellite"] as const) {
      if (phaseTotal(reviewState, "grouping", source, `${source}_split_groups_without_date`)) result.push({ kind: "grouping", source });
    }
    for (const source of ["anchor", "satellite"] as const) {
      if (phaseTotal(reviewState, "missing_invoice_value", source, `${source}_missing_invoice_value_rows`)) result.push({ kind: "missing", source });
    }
    for (const source of ["anchor", "satellite"] as const) {
      if (phaseTotal(reviewState, "tax_basis", source, `${source}_tax_basis_rows`)) result.push({ kind: "tax", source });
    }
    if (reviewState.minimal_matching_required) result.push({ kind: "minimal" });
    return result;
  }, [reviewState]);
  const [phaseIndex, setPhaseIndex] = useState(0);
  const [selections, setSelections] = useState<Record<string, string[]>>({
    anchor: reviewState.anchor_split_selected_group_keys ?? [],
    satellite: reviewState.satellite_split_selected_group_keys ?? [],
  });
  const [taxSelections, setTaxSelections] = useState<Record<Source, Record<string, "tax_heads" | "total_tax">>>({
    anchor: reviewState.anchor_tax_basis_selections ?? {},
    satellite: reviewState.satellite_tax_basis_selections ?? {},
  });
  const [consolidateTaxableValue, setConsolidateTaxableValue] = useState(true);
  const [consolidateTaxes, setConsolidateTaxes] = useState(true);
  const [aggregateInvoiceValue, setAggregateInvoiceValue] = useState(false);
  const [dateSelections, setDateSelections] = useState<Record<string, Record<string, "earliest" | "latest" | "available" | "blank">>>({
    anchor: reviewState.anchor_split_date_selections ?? {},
    satellite: reviewState.satellite_split_date_selections ?? {},
  });
  const [pagedSelections, setPagedSelections] = useState<Record<string, CompactSelection>>({
    "anchor:grouping": deserializeCompactSelection(reviewState.anchor_grouping_selection),
    "satellite:grouping": deserializeCompactSelection(reviewState.satellite_grouping_selection),
    "anchor:missing": deserializeCompactSelection(reviewState.anchor_missing_invoice_value_selection),
    "satellite:missing": deserializeCompactSelection(reviewState.satellite_missing_invoice_value_selection),
  });
  const [taxDefaults, setTaxDefaults] = useState<Record<Source, "" | "tax_heads" | "total_tax">>({
    anchor: reviewState.anchor_tax_basis_default ?? "",
    satellite: reviewState.satellite_tax_basis_default ?? "",
  });
  const [taxOverrides, setTaxOverrides] = useState<Record<Source, Record<string, "tax_heads" | "total_tax">>>({
    anchor: reviewState.anchor_tax_basis_overrides ?? {},
    satellite: reviewState.satellite_tax_basis_overrides ?? {},
  });
  const [dateDefaults, setDateDefaults] = useState<Record<Source, "" | "earliest" | "latest">>({
    anchor: reviewState.anchor_split_date_default ?? "",
    satellite: reviewState.satellite_split_date_default ?? "",
  });
  const phase = phases[phaseIndex];

  const finishPhase = () => {
    if (phaseIndex + 1 < phases.length) {
      setPhaseIndex((current) => current + 1);
      return;
    }
    onComplete({
      review_session_id: reviewState.review_session_id,
      duplicate_review_accepted: true,
      anchor_split_selected_group_keys: selections.anchor ?? [],
      satellite_split_selected_group_keys: selections.satellite ?? [],
      anchor_split_consolidate_taxable_value: consolidateTaxableValue,
      anchor_split_consolidate_taxes: consolidateTaxes,
      anchor_split_aggregate_invoice_value: aggregateInvoiceValue,
      satellite_split_consolidate_taxable_value: consolidateTaxableValue,
      satellite_split_consolidate_taxes: consolidateTaxes,
      satellite_split_aggregate_invoice_value: aggregateInvoiceValue,
      anchor_split_date_selections: dateSelections.anchor ?? {},
      satellite_split_date_selections: dateSelections.satellite ?? {},
      anchor_tax_basis_selections: taxSelections.anchor,
      satellite_tax_basis_selections: taxSelections.satellite,
      anchor_grouping_selection: serializeCompactSelection(pagedSelections["anchor:grouping"] ?? emptySelection()),
      satellite_grouping_selection: serializeCompactSelection(pagedSelections["satellite:grouping"] ?? emptySelection()),
      anchor_missing_invoice_value_selection: serializeCompactSelection(pagedSelections["anchor:missing"] ?? emptySelection()),
      satellite_missing_invoice_value_selection: serializeCompactSelection(pagedSelections["satellite:missing"] ?? emptySelection()),
      anchor_missing_invoice_value_action: "compute",
      satellite_missing_invoice_value_action: "compute",
      anchor_tax_basis_default: taxDefaults.anchor,
      satellite_tax_basis_default: taxDefaults.satellite,
      anchor_tax_basis_overrides: taxOverrides.anchor,
      satellite_tax_basis_overrides: taxOverrides.satellite,
      anchor_split_date_default: dateDefaults.anchor,
      satellite_split_date_default: dateDefaults.satellite,
    });
  };

  if (!phase) return null;
  if (phase.kind === "minimal") {
    const minimalState = reviewState as PurchaseReviewState;
    return <MinimalMatchingPhaseModal
      reviewState={minimalState}
      isBusy={isBusy}
      title={`Minimal Matching — ${reviewState.minimal_source_label || anchorLabel}`}
      onClose={onClose}
      onContinue={async (state) => onComplete(state)}
    />;
  }

  const source = phase.source;
  const sourceLabel = source === "anchor" ? anchorLabel : satelliteLabel;
  const manifest = (reviewState.review_phases ?? []).find((item: any) => item.phase_id === (
    phase.kind === "tax" ? "tax_basis" : phase.kind === "missing" ? "missing_invoice_value" : "grouping"
  ) && item.scope === source);
  const selectionKey = `${source}:${phase.kind}`;
  const pagedSelection = pagedSelections[selectionKey] ?? emptySelection();
  if (manifest && reviewState.review_session_id && phase.kind === "missing") {
    return <PagedInvoicePhaseModal
      sessionId={reviewState.review_session_id} manifest={manifest} selection={pagedSelection}
      phaseLabel={`Phase ${phaseIndex + 1} of ${phases.length}`} isBusy={isBusy}
      title={`Invoice values missing — ${sourceLabel}`} applyLabel="Compute Invoice Values"
      onClose={onClose} onBack={() => phaseIndex > 0 ? setPhaseIndex((current) => current - 1) : onClose()}
      onSkip={finishPhase}
      onToggle={(key) => setPagedSelections((current) => ({ ...current, [selectionKey]: toggleCompactSelection(pagedSelection, key) }))}
      onSelectAll={() => setPagedSelections((current) => ({ ...current, [selectionKey]: allSelection() }))}
      onClearAll={() => setPagedSelections((current) => ({ ...current, [selectionKey]: emptySelection() }))}
      onApply={finishPhase}
    />;
  }
  if (phase.kind === "tax") {
    if (manifest && reviewState.review_session_id) {
      return <PagedTaxBasisPhaseModal
        sessionId={reviewState.review_session_id} manifest={manifest}
        defaultBasis={taxDefaults[source]} overrides={taxOverrides[source]} isBusy={isBusy}
        onClose={onClose} onBack={() => phaseIndex > 0 ? setPhaseIndex((current) => current - 1) : onClose()}
        onDefault={(basis) => {
          setTaxDefaults((current) => ({ ...current, [source]: basis }));
          setTaxOverrides((current) => ({ ...current, [source]: {} }));
        }}
        onChange={(key, basis) => setTaxOverrides((current) => ({ ...current, [source]: { ...current[source], [key]: basis } }))}
        onApply={finishPhase}
      />;
    }
    const rows = (reviewState[`${source}_tax_basis_rows`] ?? []) as PurchaseReviewTaxBasisRow[];
    return <TaxBasisPhaseModal
      rows={rows}
      selections={taxSelections[source]}
      isBusy={isBusy}
      onClose={onClose}
      onBack={() => phaseIndex > 0 ? setPhaseIndex((current) => current - 1) : onClose()}
      onChange={(rowId, basis) => setTaxSelections((current) => ({ ...current, [source]: { ...current[source], [String(rowId)]: basis } }))}
      onApplyAll={(basis) => setTaxSelections((current) => ({ ...current, [source]: Object.fromEntries(rows.map((row) => [String(row.row_id), basis])) }))}
      onClearAll={() => setTaxSelections((current) => ({ ...current, [source]: {} }))}
      onApply={finishPhase}
    />;
  }

  const groups = (reviewState[`${source}_split_groups_without_date`] ?? []) as PurchaseReviewSplitGroup[];
  const selected = selections[source] ?? [];
  const canMerge = selected.length > 0 && (consolidateTaxableValue || consolidateTaxes || aggregateInvoiceValue) && selected.every((key) => !groups.find((group) => group.group_key === key)?.requires_date_selection || Boolean(dateSelections[source]?.[key]));
  if (manifest && reviewState.review_session_id) {
    return <PagedGroupingPhaseModal
      sessionId={reviewState.review_session_id} manifest={manifest} selection={pagedSelection}
      consolidateTaxableValue={consolidateTaxableValue} consolidateTaxes={consolidateTaxes}
      aggregateInvoiceValue={aggregateInvoiceValue} dateDefault={dateDefaults[source]}
      dateSelections={dateSelections[source] ?? {}} isBusy={isBusy} onClose={onClose}
      onBack={() => phaseIndex > 0 ? setPhaseIndex((current) => current - 1) : onClose()}
      onSkip={finishPhase}
      onToggle={(key, predicateMatch) => setPagedSelections((current) => ({ ...current, [selectionKey]: toggleCompactSelection(pagedSelection, key, predicateMatch) }))}
      onSelectPredicate={(predicate) => setPagedSelections((current) => ({ ...current, [selectionKey]: { mode: "predicate", predicate, include: new Set(), exclude: new Set() } }))}
      onSelectAll={() => setPagedSelections((current) => ({ ...current, [selectionKey]: allSelection() }))}
      onClearAll={() => setPagedSelections((current) => ({ ...current, [selectionKey]: emptySelection() }))}
      onToggleTaxableValue={setConsolidateTaxableValue} onToggleTaxes={setConsolidateTaxes}
      onToggleInvoiceValue={setAggregateInvoiceValue}
      onDateDefault={(value) => setDateDefaults((current) => ({ ...current, [source]: value }))}
      onDateSelection={(key, value) => setDateSelections((current) => ({ ...current, [source]: { ...(current[source] ?? {}), [key]: value } }))}
      onApply={finishPhase}
    />;
  }
  return <GroupingPhaseModal
    title={`Duplicate invoices — ${sourceLabel}`}
    subtitle={`${selected.length} of ${groups.length} selected`}
    groups={groups}
    selectedGroupKeys={selected}
    consolidateTaxableValue={consolidateTaxableValue}
    consolidateTaxes={consolidateTaxes}
    aggregateInvoiceValue={aggregateInvoiceValue}
    dateSelections={dateSelections[source] ?? {}}
    canMerge={canMerge}
    isBusy={isBusy}
    onClose={onClose}
    onBack={() => phaseIndex > 0 ? setPhaseIndex((current) => current - 1) : onClose()}
    onSkip={finishPhase}
    onToggleGroup={(key) => setSelections((current) => {
      const currentSelected = current[source] ?? [];
      return { ...current, [source]: currentSelected.includes(key) ? currentSelected.filter((item) => item !== key) : [...currentSelected, key] };
    })}
    onSetSelectedGroupKeys={(groupKeys) => setSelections((current) => ({ ...current, [source]: groupKeys }))}
    onSelectAll={() => setSelections((current) => ({ ...current, [source]: groups.filter((group) => !group.blocked).map((group) => group.group_key) }))}
    onClearAll={() => setSelections((current) => ({ ...current, [source]: [] }))}
    onToggleTaxableValue={setConsolidateTaxableValue}
    onToggleTaxes={setConsolidateTaxes}
    onToggleInvoiceValue={setAggregateInvoiceValue}
    onDateSelection={(key, selection) => setDateSelections((current) => ({ ...current, [source]: { ...(current[source] ?? {}), [key]: selection } }))}
    onApplyDateSelectionToAll={(selection) => setDateSelections((current) => ({ ...current, [source]: Object.fromEntries(selected.map((key) => {
      const group = groups.find((item) => item.group_key === key);
      return [key, (group?.available_dates?.length ?? 0) > 1 ? selection : "available"];
    })) }))}
    onApply={finishPhase}
  />;
}

function phaseTotal(reviewState: Record<string, any>, phaseId: string, scope: Source, legacyKey: string): number {
  const manifest = (reviewState.review_phases ?? []).find(
    (item: any) => item.phase_id === phaseId && item.scope === scope,
  );
  return Number(manifest?.total_count ?? (reviewState[legacyKey] ?? []).length);
}
