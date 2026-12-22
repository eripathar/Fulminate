import { formatMoney } from "../../../../shared/utils/formatting";
import type {
  PurchaseReviewMissingInvoiceValueRow,
  PurchaseReviewNegativeRow,
} from "../../purchaseRecoRecords";
import { PurchaseRecoModal } from "./PurchaseRecoModal";

type InvoiceSelectionRow = PurchaseReviewMissingInvoiceValueRow | PurchaseReviewNegativeRow;

type InvoiceSelectionPhaseProps = {
  rows: InvoiceSelectionRow[];
  selectedRowIds: number[];
  phaseLabel: string;
  isBusy: boolean;
  title: string;
  subtitle: string;
  applyLabel: string;
  selectAllLabel: string;
  onClose: () => void;
  onBack: () => void;
  onSkip: () => void;
  onToggleRow: (rowId: number) => void;
  onSelectAll: () => void;
  onClearAll: () => void;
  onApply: () => void;
};

type MissingInvoiceValuePhaseProps = {
  rows: PurchaseReviewMissingInvoiceValueRow[];
  selectedRowIds: number[];
  phaseLabel: string;
  isBusy: boolean;
  onClose: () => void;
  onBack: () => void;
  onSkip: () => void;
  onToggleRow: (rowId: number) => void;
  onSelectAll: () => void;
  onClearAll: () => void;
  onApply: () => void;
};

type NegativePhaseProps = {
  rows: PurchaseReviewNegativeRow[];
  selectedRowIds: number[];
  phaseLabel: string;
  isBusy: boolean;
  title: string;
  subtitle: string;
  applyLabel: string;
  onClose: () => void;
  onBack: () => void;
  onSkip: () => void;
  onToggleRow: (rowId: number) => void;
  onSelectAll: () => void;
  onClearAll: () => void;
  onApply: () => void;
};

function hasNegativeValue(row: InvoiceSelectionRow, key: "taxable_value" | "igst" | "cgst" | "sgst" | "cess" | "invoice_value") {
  return Number(row[key] ?? 0) < 0;
}

function InvoiceSelectionPhaseModal({
  rows,
  selectedRowIds,
  phaseLabel,
  isBusy,
  title,
  subtitle,
  applyLabel,
  selectAllLabel,
  onClose,
  onBack,
  onSkip,
  onToggleRow,
  onSelectAll,
  onClearAll,
  onApply,
}: InvoiceSelectionPhaseProps) {
  return (
    <PurchaseRecoModal
      title={title}
      subtitle={subtitle}
      width="wide"
      onClose={onClose}
      headerActions={
        <div className="purchase-prologue-modal__actions">
          <button type="button" className="purchase-button purchase-button--ghost" onClick={onSkip}>
            Skip
          </button>
          <button type="button" className="purchase-button purchase-button--primary" disabled={selectedRowIds.length === 0 || isBusy} onClick={onApply}>
            {applyLabel}
          </button>
        </div>
      }
      actions={
        <button type="button" className="purchase-button purchase-button--ghost" onClick={onBack}>
          <span aria-hidden="true">&larr;</span> Back
        </button>
      }
    >
      <div className="purchase-prologue-phase-pill">{phaseLabel}</div>
      <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact">
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onSelectAll}>
          {selectAllLabel}
        </button>
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onClearAll} disabled={selectedRowIds.length === 0}>
          Clear All
        </button>
      </div>
      <div className="purchase-table-wrap purchase-prologue-table-wrap">
        <table className="purchase-table purchase-prologue-table">
          <thead>
            <tr>
              <th />
              <th>Invoice</th>
              <th>Date</th>
              <th>Party</th>
              <th>GSTIN</th>
              <th>Taxable</th>
              <th>IGST</th>
              <th>CGST</th>
              <th>SGST</th>
              <th>CESS</th>
              <th>Invoice Value</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.row_id}>
                <td>
                  <input
                    type="checkbox"
                    className="ui-check__input"
                    checked={selectedRowIds.includes(row.row_id)}
                    onChange={() => onToggleRow(row.row_id)}
                    aria-label={`Select row ${row.invoice_number || row.row_id}`}
                  />
                </td>
                <td>{row.invoice_number}</td>
                <td>{row.invoice_date}</td>
                <td>{row.party}</td>
                <td className="u-mono-code u-allow-select">{row.gstin}</td>
                <td className={`u-tabular-nums${hasNegativeValue(row, "taxable_value") ? " purchase-prologue-value--negative" : ""}`}>{formatMoney(row.taxable_value)}</td>
                <td className={`u-tabular-nums${hasNegativeValue(row, "igst") ? " purchase-prologue-value--negative" : ""}`}>{formatMoney(row.igst)}</td>
                <td className={`u-tabular-nums${hasNegativeValue(row, "cgst") ? " purchase-prologue-value--negative" : ""}`}>{formatMoney(row.cgst)}</td>
                <td className={`u-tabular-nums${hasNegativeValue(row, "sgst") ? " purchase-prologue-value--negative" : ""}`}>{formatMoney(row.sgst)}</td>
                <td className={`u-tabular-nums${hasNegativeValue(row, "cess") ? " purchase-prologue-value--negative" : ""}`}>{formatMoney(row.cess)}</td>
                <td className={`u-tabular-nums${hasNegativeValue(row, "invoice_value") ? " purchase-prologue-value--negative" : ""}`}>{formatMoney(row.invoice_value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </PurchaseRecoModal>
  );
}

export function MissingInvoiceValuePhaseModal({
  rows,
  selectedRowIds,
  phaseLabel,
  isBusy,
  onClose,
  onBack,
  onSkip,
  onToggleRow,
  onSelectAll,
  onClearAll,
  onApply,
}: MissingInvoiceValuePhaseProps) {
  return (
    <InvoiceSelectionPhaseModal
      rows={rows}
      selectedRowIds={selectedRowIds}
      phaseLabel={phaseLabel}
      isBusy={isBusy}
      title="Invoice values missing"
      subtitle={`${selectedRowIds.length} of ${rows.length} selected`}
      applyLabel="Compute Invoice Values"
      selectAllLabel="Select All"
      onClose={onClose}
      onBack={onBack}
      onSkip={onSkip}
      onToggleRow={onToggleRow}
      onSelectAll={onSelectAll}
      onClearAll={onClearAll}
      onApply={onApply}
    />
  );
}

export function NegativePhaseModal({
  rows,
  selectedRowIds,
  phaseLabel,
  isBusy,
  title,
  subtitle,
  applyLabel,
  onClose,
  onBack,
  onSkip,
  onToggleRow,
  onSelectAll,
  onClearAll,
  onApply,
}: NegativePhaseProps) {
  return (
    <InvoiceSelectionPhaseModal
      rows={rows}
      selectedRowIds={selectedRowIds}
      phaseLabel={phaseLabel}
      isBusy={isBusy}
      title={title}
      subtitle={subtitle}
      applyLabel={applyLabel}
      selectAllLabel="Select All"
      onClose={onClose}
      onBack={onBack}
      onSkip={onSkip}
      onToggleRow={onToggleRow}
      onSelectAll={onSelectAll}
      onClearAll={onClearAll}
      onApply={onApply}
    />
  );
}

export function DebitNoteDirectionPhaseModal({ rows, actions, phaseLabel, isBusy, onClose, onBack, onSkip, onAction, onApply }: {
  rows: PurchaseReviewNegativeRow[]; actions: Record<string, "convert_to_credit_note" | "make_positive_debit_note">;
  phaseLabel: string; isBusy: boolean; onClose: () => void; onBack: () => void; onSkip: () => void;
  onAction: (rowId: number, action: "convert_to_credit_note" | "make_positive_debit_note") => void; onApply: () => void;
}) {
  return <PurchaseRecoModal title="Debit notes found with negative signs" subtitle="Choose the treatment for each Purchase Register row." width="wide" onClose={onClose}
    headerActions={<div className="purchase-prologue-modal__actions"><button type="button" className="purchase-button purchase-button--ghost" onClick={onSkip}>Skip</button><button type="button" className="purchase-button purchase-button--primary" disabled={isBusy} onClick={onApply}>Continue</button></div>}
    actions={<button type="button" className="purchase-button purchase-button--ghost" onClick={onBack}><span aria-hidden="true">&larr;</span> Back</button>}>
    <div className="purchase-prologue-phase-pill">{phaseLabel}</div>
    {rows.map((row) => <div key={row.row_id} className="purchase-prologue-toggle-row"><span>{row.invoice_number || `Row ${row.row_id}`}</span><label><input type="radio" checked={actions[String(row.row_id)] === "convert_to_credit_note"} onChange={() => onAction(row.row_id, "convert_to_credit_note")} /> Convert to Credit Note</label><label><input type="radio" checked={actions[String(row.row_id)] !== "convert_to_credit_note"} onChange={() => onAction(row.row_id, "make_positive_debit_note")} /> Make positive and continue as Debit Note</label></div>)}
  </PurchaseRecoModal>;
}

export { GroupingPhaseModal } from "./GroupingPhaseModal";
