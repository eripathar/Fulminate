import { useCallback } from "react";
import { formatMoney } from "../../../../shared/utils/formatting";
import { getReviewPage } from "../../reviewApi";
import type {
  PurchaseReviewMissingInvoiceValueRow,
  PurchaseReviewNegativeRow,
  PurchaseReviewTaxBasisRow,
  ReviewPhaseManifest,
} from "../../purchaseRecoRecords";
import {
  compactSelectedCount,
  isCompactSelected,
  type CompactSelection,
} from "./compactReviewDecisions";
import { PurchaseRecoModal } from "./PurchaseRecoModal";
import { VirtualReviewTable } from "./VirtualReviewTable";

type Positioned<T> = T & { position: number; row_key: string };
type InvoiceRow = PurchaseReviewMissingInvoiceValueRow | PurchaseReviewNegativeRow;

type InvoiceProps = {
  sessionId: string;
  manifest: ReviewPhaseManifest;
  selection: CompactSelection;
  phaseLabel: string;
  isBusy: boolean;
  title: string;
  subtitle?: string;
  applyLabel: string;
  onClose: () => void;
  onBack: () => void;
  onSkip: () => void;
  onToggle: (key: string) => void;
  onSelectAll: () => void;
  onClearAll: () => void;
  onApply: () => void;
};

function isNegative(row: InvoiceRow, key: keyof InvoiceRow) {
  return Number(row[key] ?? 0) < 0;
}

export function PagedInvoicePhaseModal(props: InvoiceProps) {
  const {
    sessionId, manifest, selection, phaseLabel, isBusy, title, subtitle, applyLabel,
    onClose, onBack, onSkip, onToggle, onSelectAll, onClearAll, onApply,
  } = props;
  const selectedCount = compactSelectedCount(selection, manifest.selectable_count);
  const loadPage = useCallback(async (start: number, limit: number) => (
    await getReviewPage<InvoiceRow>({
      sessionId,
      phaseId: manifest.phase_id,
      scope: manifest.scope,
      start,
      limit,
    })
  ).rows, [manifest.phase_id, manifest.scope, sessionId]);

  return (
    <PurchaseRecoModal
      title={title}
      subtitle={subtitle ?? `${selectedCount} of ${manifest.total_count} selected`}
      width="wide"
      onClose={onClose}
      headerActions={<div className="purchase-prologue-modal__actions">
        <button type="button" className="purchase-button purchase-button--ghost" onClick={onSkip}>Skip</button>
        <button type="button" className="purchase-button purchase-button--primary" disabled={selectedCount === 0 || isBusy} onClick={onApply}>{applyLabel}</button>
      </div>}
      actions={<button type="button" className="purchase-button purchase-button--ghost" onClick={onBack}><span aria-hidden="true">&larr;</span> Back</button>}
    >
      <div className="purchase-prologue-phase-pill">{phaseLabel}</div>
      <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact">
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onSelectAll}>Select All</button>
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onClearAll} disabled={selectedCount === 0}>Clear All</button>
      </div>
      <VirtualReviewTable<Positioned<InvoiceRow>>
        total={manifest.total_count}
        ariaLabel={title}
        loadPage={loadPage}
        columns={<tr><th /><th>Invoice</th><th>Date</th><th>Party</th><th>GSTIN</th><th>Taxable</th><th>IGST</th><th>CGST</th><th>SGST</th><th>CESS</th><th>Invoice Value</th></tr>}
        renderRow={(row) => <>
          <td><input type="checkbox" className="ui-check__input" checked={isCompactSelected(selection, row.row_key)} onChange={() => onToggle(row.row_key)} aria-label={`Select row ${row.invoice_number || row.row_key}`} /></td>
          <td>{row.invoice_number}</td><td>{row.invoice_date}</td><td>{row.party}</td><td className="u-mono-code u-allow-select">{row.gstin}</td>
          {(["taxable_value", "igst", "cgst", "sgst", "cess", "invoice_value"] as const).map((key) => (
            <td key={key} className={`u-tabular-nums${isNegative(row, key) ? " purchase-prologue-value--negative" : ""}`}>{formatMoney(row[key])}</td>
          ))}
        </>}
      />
    </PurchaseRecoModal>
  );
}

type TaxProps = {
  sessionId: string;
  manifest: ReviewPhaseManifest;
  defaultBasis: "" | "tax_heads" | "total_tax";
  overrides: Record<string, "tax_heads" | "total_tax">;
  isBusy: boolean;
  onClose: () => void;
  onBack: () => void;
  onDefault: (basis: "" | "tax_heads" | "total_tax") => void;
  onChange: (key: string, basis: "tax_heads" | "total_tax") => void;
  onApply: () => void;
};

export function PagedTaxBasisPhaseModal(props: TaxProps) {
  const { sessionId, manifest, defaultBasis, overrides, isBusy, onClose, onBack, onDefault, onChange, onApply } = props;
  const loadPage = useCallback(async (start: number, limit: number) => (
    await getReviewPage<PurchaseReviewTaxBasisRow>({
      sessionId,
      phaseId: manifest.phase_id,
      scope: manifest.scope,
      start,
      limit,
    })
  ).rows, [manifest.phase_id, manifest.scope, sessionId]);
  const resolvedCount = defaultBasis ? manifest.total_count : Object.keys(overrides).length;

  return (
    <PurchaseRecoModal title="Total Tax conflicts" width="wide" showEyebrow={false} onClose={onClose}>
      <p className="purchase-review-note">Total Tax differs from the individual heads. Choose the amount to use for matching for each invoice.</p>
      <div className="purchase-status-actions">
        <button type="button" className="purchase-button purchase-button--ghost" onClick={() => onDefault("tax_heads")} disabled={isBusy}>Use tax heads for all</button>
        <button type="button" className="purchase-button purchase-button--ghost" onClick={() => onDefault("total_tax")} disabled={isBusy}>Use Total Tax for all</button>
        <button type="button" className="purchase-button purchase-button--ghost" onClick={() => onDefault("")} disabled={isBusy || (!defaultBasis && !Object.keys(overrides).length)}>Clear all</button>
      </div>
      <VirtualReviewTable<Positioned<PurchaseReviewTaxBasisRow>>
        total={manifest.total_count}
        ariaLabel="Total Tax conflicts"
        loadPage={loadPage}
        columns={<tr><th>Row</th><th>Invoice</th><th>Total Tax</th><th>Tax heads</th><th>Variance</th><th>Basis</th></tr>}
        renderRow={(row) => {
          const basis = overrides[row.row_key] ?? defaultBasis;
          return <>
            <td>{row.source_row ?? row.row_id}</td><td>{row.invoice_number}</td><td>{row.total_tax}</td><td>{row.tax_head_sum}</td><td>{row.variance}</td>
            <td><div className="purchase-radio-stack">
              <label className="purchase-radio"><input type="radio" name={`tax-basis-${row.row_key}`} checked={basis === "tax_heads"} onChange={() => onChange(row.row_key, "tax_heads")} /> <span>Use tax heads</span></label>
              <label className="purchase-radio"><input type="radio" name={`tax-basis-${row.row_key}`} checked={basis === "total_tax"} onChange={() => onChange(row.row_key, "total_tax")} /> <span>Use Total Tax</span></label>
            </div></td>
          </>;
        }}
      />
      <div className="purchase-status-actions"><button type="button" className="purchase-button purchase-button--ghost" onClick={onBack} disabled={isBusy}>Back</button><button type="button" className="purchase-button purchase-button--primary" onClick={onApply} disabled={isBusy || resolvedCount < manifest.total_count}>Apply selections</button></div>
    </PurchaseRecoModal>
  );
}
