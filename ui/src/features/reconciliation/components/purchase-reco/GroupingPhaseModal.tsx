import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { formatMoney } from "../../../../shared/utils/formatting";
import type { PurchaseReviewSplitGroup } from "../../purchaseRecoRecords";
import { PurchaseRecoModal } from "./PurchaseRecoModal";

type Props = {
  groups: PurchaseReviewSplitGroup[];
  selectedGroupKeys: string[];
  consolidateTaxableValue: boolean;
  consolidateTaxes: boolean;
  aggregateInvoiceValue: boolean;
  dateSelections: Record<string, "earliest" | "latest" | "available" | "blank">;
  canMerge: boolean;
  isBusy: boolean;
  onClose: () => void;
  onBack: () => void;
  onSkip: () => void;
  onToggleGroup: (groupKey: string) => void;
  onSetSelectedGroupKeys: (groupKeys: string[]) => void;
  onSelectAll: () => void;
  onClearAll: () => void;
  onToggleTaxableValue: (checked: boolean) => void;
  onToggleTaxes: (checked: boolean) => void;
  onToggleInvoiceValue: (checked: boolean) => void;
  onDateSelection: (groupKey: string, selection: "earliest" | "latest" | "available" | "blank") => void;
  onApplyDateSelectionToAll: (selection: "earliest" | "latest") => void;
  onApply: () => void;
  title?: string;
  subtitle?: string;
};

type PurchaseRecoGroupListProps = {
  children: ReactNode;
  compact?: boolean;
};

export function PurchaseRecoGroupList({ children, compact = false }: PurchaseRecoGroupListProps) {
  return <div className={`purchase-prologue-group-list${compact ? " purchase-prologue-group-list--compact" : ""}`}>{children}</div>;
}

type QuickSelectMode = "same_date" | "same_invoice_value" | "same_date_and_invoice_value";

function hasSingleNonBlankValue(values: unknown[]): boolean {
  if (values.length === 0 || values.some((value) => value === null || value === undefined || String(value).trim() === "")) return false;
  return values.every((value) => String(value).trim() === String(values[0]).trim());
}

function hasSingleNonBlankAmount(values: unknown[]): boolean {
  if (values.length === 0 || values.some((value) => value === null || value === undefined || String(value).trim() === "")) return false;
  const amounts = values.map(Number);
  return amounts.every(Number.isFinite) && amounts.every((amount) => amount === amounts[0]);
}

function groupMatchesQuickSelect(group: PurchaseReviewSplitGroup, mode: QuickSelectMode): boolean {
  if (group.blocked || !group.members?.length) return false;
  const sameDate = hasSingleNonBlankValue(group.members.map((member) => member.invoice_date));
  const sameInvoiceValue = hasSingleNonBlankAmount(group.members.map((member) => member.invoice_value));
  return mode === "same_date" ? sameDate : mode === "same_invoice_value" ? sameInvoiceValue : sameDate && sameInvoiceValue;
}

function matchingGroupKeys(groups: PurchaseReviewSplitGroup[], mode: QuickSelectMode): string[] {
  return groups.filter((group) => groupMatchesQuickSelect(group, mode)).map((group) => group.group_key);
}

const PurchaseRecoGroupDetails = memo(function PurchaseRecoGroupDetails({ group }: { group: PurchaseReviewSplitGroup }) {
  return (
    <div className="purchase-table-wrap purchase-prologue-table-wrap">
      <table className="purchase-table purchase-prologue-table purchase-prologue-table--group">
        <thead><tr><th>Row</th><th>Date</th><th>Taxable</th><th>IGST</th><th>CGST</th><th>SGST</th><th>CESS</th><th>Invoice Value</th></tr></thead>
        <tbody>
          {(group.members ?? []).map((member) => <tr key={`${group.group_key}-${member.row_id ?? member.source_row}`}>
            <td>#{member.source_row}{group.blocked && member.document_type && <> · {member.document_type}</>}</td>
            <td>{member.invoice_date || "-"}</td><td className="u-tabular-nums">{formatMoney(member.taxable_value)}</td><td className="u-tabular-nums">{formatMoney(member.igst)}</td><td className="u-tabular-nums">{formatMoney(member.cgst)}</td><td className="u-tabular-nums">{formatMoney(member.sgst)}</td><td className="u-tabular-nums">{formatMoney(member.cess)}</td><td className="u-tabular-nums">{formatMoney(member.invoice_value)}</td></tr>)}
          <tr className="purchase-prologue-conso-row"><td>Conso</td><td>-</td><td className="u-tabular-nums">{formatMoney(group.combined?.taxable_value)}</td><td className="u-tabular-nums">{formatMoney(group.combined?.igst)}</td><td className="u-tabular-nums">{formatMoney(group.combined?.cgst)}</td><td className="u-tabular-nums">{formatMoney(group.combined?.sgst)}</td><td className="u-tabular-nums">{formatMoney(group.combined?.cess)}</td><td className="u-tabular-nums">{formatMoney(group.combined?.invoice_value)}</td></tr>
        </tbody>
      </table>
    </div>
  );
});

const PurchaseRecoGroupCard = memo(function PurchaseRecoGroupCard({ group, selected, onToggle }: { group: PurchaseReviewSplitGroup; selected: boolean; onToggle: (groupKey: string) => void }) {
  return (
    <article className="purchase-prologue-group-card">
      <div className="purchase-prologue-group-card__header">
        <label className="purchase-prologue-group-card__selector"><input className="ui-check__input" type="checkbox" checked={selected} disabled={Boolean(group.blocked)} onChange={() => onToggle(group.group_key)} /><span>{group.title}</span></label>
        <div className="purchase-prologue-group-card__meta"><span>{group.subtitle}</span>{group.mixed_dates ? <span className="purchase-prologue-warning">Mixed dates</span> : null}{group.blocked ? <span className="purchase-prologue-warning">{group.blocked_reason}</span> : null}</div>
      </div>
      <PurchaseRecoGroupDetails group={group} />
    </article>
  );
});

export function GroupingPhaseModal(props: Props) {
  const {
    groups, selectedGroupKeys, consolidateTaxableValue, consolidateTaxes,
    aggregateInvoiceValue, dateSelections, canMerge, isBusy, onClose, onBack, onSkip, onToggleGroup, onSetSelectedGroupKeys,
    onSelectAll, onClearAll, onToggleTaxableValue, onToggleTaxes, onToggleInvoiceValue, onDateSelection, onApplyDateSelectionToAll, onApply, title = "Multi-Row Invoice Grouping", subtitle,
  } = props;
  const [quickSelectOpen, setQuickSelectOpen] = useState(false);
  const [quickSelectMode, setQuickSelectMode] = useState<QuickSelectMode>("same_date_and_invoice_value");
  const selectedGroupKeySet = useMemo(() => new Set(selectedGroupKeys), [selectedGroupKeys]);
  const onToggleGroupRef = useRef(onToggleGroup);
  useEffect(() => {
    onToggleGroupRef.current = onToggleGroup;
  }, [onToggleGroup]);
  const toggleGroup = useCallback((groupKey: string) => onToggleGroupRef.current(groupKey), []);
  const applyQuickSelect = (mode: QuickSelectMode) => {
    onSetSelectedGroupKeys(matchingGroupKeys(groups, mode));
  };
  useEffect(() => {
    onSetSelectedGroupKeys(matchingGroupKeys(groups, "same_date_and_invoice_value"));
  }, [groups]);
  const chooseQuickSelect = (mode: QuickSelectMode) => {
    setQuickSelectMode(mode);
    setQuickSelectOpen(false);
    applyQuickSelect(mode);
  };
  return (
    <PurchaseRecoModal
      title={title}
      subtitle={subtitle ?? `${selectedGroupKeys.length} of ${groups.length} selected`}
      width="wide"
      showEyebrow={false}
      onClose={onClose}
      headerActions={<div className="purchase-prologue-modal__actions"><button type="button" className="purchase-button purchase-button--ghost" onClick={onSkip}>Skip</button><button type="button" className="purchase-button purchase-button--primary" disabled={!canMerge || isBusy} onClick={onApply}>Merge selected as single rows</button></div>}
      actions={<button type="button" className="purchase-button purchase-button--ghost" onClick={onBack}><span aria-hidden="true">&larr;</span> Back</button>}
    >
      <div className="purchase-prologue-toggle-row">
        <span>Consolidate:</span>
        <label className="purchase-check purchase-check--subtle"><input className="ui-check__input" type="checkbox" checked={consolidateTaxableValue} onChange={(event) => onToggleTaxableValue(event.target.checked)} /><span>Taxable Value</span></label>
        <label className="purchase-check purchase-check--subtle"><input className="ui-check__input" type="checkbox" checked={consolidateTaxes} onChange={(event) => onToggleTaxes(event.target.checked)} /><span>Taxes</span></label>
        <label className="purchase-check purchase-check--subtle"><input className="ui-check__input" type="checkbox" checked={aggregateInvoiceValue} onChange={(event) => onToggleInvoiceValue(event.target.checked)} /><span>Invoice value</span></label>
      </div>
      <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact">
        <div className="purchase-prologue-quick-select">
          <span>Quick Select:</span>
          <div className="purchase-prologue-quick-select__menu-wrap">
            <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" aria-haspopup="menu" aria-expanded={quickSelectOpen} onClick={() => setQuickSelectOpen((open) => !open)}>
              {quickSelectMode === "same_date" ? "Same Date" : quickSelectMode === "same_invoice_value" ? "Same Invoice Value" : "Same Date + Invoice Value"} <span aria-hidden="true">▼</span>
            </button>
            {quickSelectOpen ? <div className="purchase-prologue-quick-select__menu" role="menu">
              <button type="button" role="menuitem" onClick={() => chooseQuickSelect("same_date")}>Same Date</button>
              <button type="button" role="menuitem" onClick={() => chooseQuickSelect("same_invoice_value")}>Same Invoice Value</button>
              <button type="button" role="menuitem" onClick={() => chooseQuickSelect("same_date_and_invoice_value")}>Same Date + Invoice Value</button>
            </div> : null}
          </div>
        </div>
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onSelectAll}>Select All</button>
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onClearAll} disabled={selectedGroupKeys.length === 0}>Clear All</button>
      </div>
      {groups.some((group) => selectedGroupKeySet.has(group.group_key) && group.requires_date_selection) ? <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact"><span>Retained date:</span><button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onApplyDateSelectionToAll("earliest")}>Use Earliest for all</button><button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onApplyDateSelectionToAll("latest")}>Use Latest for all</button></div> : null}
      <PurchaseRecoGroupList>
        {groups.map((group) => <div key={group.group_key}><PurchaseRecoGroupCard group={group} selected={selectedGroupKeySet.has(group.group_key)} onToggle={toggleGroup} />{selectedGroupKeySet.has(group.group_key) && group.requires_date_selection ? <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact"><span>Choose date:</span>{(group.available_dates?.length ?? 0) > 1 ? <><button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onDateSelection(group.group_key, "earliest")}>Earliest</button><button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onDateSelection(group.group_key, "latest")}>Latest</button></> : null}{group.has_blank_dates ? <><button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onDateSelection(group.group_key, "available")}>Use available date</button><button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onDateSelection(group.group_key, "blank")}>Keep blank</button></> : null}<strong>{dateSelections[group.group_key] ? `Selected: ${dateSelections[group.group_key]}` : "Required"}</strong></div> : null}</div>)}
      </PurchaseRecoGroupList>
    </PurchaseRecoModal>
  );
}
