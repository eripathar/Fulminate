import type { PurchaseReviewTaxBasisRow } from "../../purchaseRecoRecords";
import { PurchaseRecoModal } from "./PurchaseRecoModal";

type Props = {
  rows: PurchaseReviewTaxBasisRow[];
  selections: Record<string, "tax_heads" | "total_tax">;
  isBusy: boolean;
  onClose: () => void;
  onBack: () => void;
  onChange: (rowId: number, basis: "tax_heads" | "total_tax") => void;
  onApplyAll: (basis: "tax_heads" | "total_tax") => void;
  onClearAll: () => void;
  onApply: () => void;
};

export function TaxBasisPhaseModal({ rows, selections, isBusy, onClose, onBack, onChange, onApplyAll, onClearAll, onApply }: Props) {
  const complete = rows.every((row) => selections[String(row.row_id)]);
  return (
    <PurchaseRecoModal title="Total Tax conflicts" width="wide" showEyebrow={false} onClose={onClose}>
      <p className="purchase-review-note">Total Tax differs from the individual heads. Choose the amount to use for matching for each invoice.</p>
      <div className="purchase-status-actions">
        <button type="button" className="purchase-button purchase-button--ghost" onClick={() => onApplyAll("tax_heads")} disabled={isBusy}>Use tax heads for all</button>
        <button type="button" className="purchase-button purchase-button--ghost" onClick={() => onApplyAll("total_tax")} disabled={isBusy}>Use Total Tax for all</button>
        <button type="button" className="purchase-button purchase-button--ghost" onClick={onClearAll} disabled={isBusy || !Object.keys(selections).length}>Clear all</button>
      </div>
      <div className="purchase-table-wrap purchase-prologue-table-wrap">
        <table className="purchase-table purchase-prologue-table"><thead><tr><th>Row</th><th>Invoice</th><th>Total Tax</th><th>Tax heads</th><th>Variance</th><th>Basis</th></tr></thead>
          <tbody>{rows.map((row) => <tr key={row.row_id}><td>{row.source_row ?? row.row_id}</td><td>{row.invoice_number}</td><td>{row.total_tax}</td><td>{row.tax_head_sum}</td><td>{row.variance}</td><td>
            <div className="purchase-radio-stack">
              <label className="purchase-radio"><input type="radio" name={`tax-basis-${row.row_id}`} checked={selections[String(row.row_id)] === "tax_heads"} onChange={() => onChange(row.row_id, "tax_heads")} /> <span>Use tax heads</span></label>
              <label className="purchase-radio"><input type="radio" name={`tax-basis-${row.row_id}`} checked={selections[String(row.row_id)] === "total_tax"} onChange={() => onChange(row.row_id, "total_tax")} /> <span>Use Total Tax</span></label>
            </div>
          </td></tr>)}</tbody>
        </table>
      </div>
      <div className="purchase-status-actions"><button type="button" className="purchase-button purchase-button--ghost" onClick={onBack} disabled={isBusy}>Back</button><button type="button" className="purchase-button purchase-button--primary" onClick={onApply} disabled={isBusy || !complete}>Apply selections</button></div>
    </PurchaseRecoModal>
  );
}
