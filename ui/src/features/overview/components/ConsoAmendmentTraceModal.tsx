import type { ConsoInputPrompt } from "../consoRecords";
import { PurchaseRecoModal } from "../../reconciliation/components/purchase-reco/PurchaseRecoModal";

type Props = {
  prompt: ConsoInputPrompt;
  onAction: (action: string) => void;
  onClose: () => void;
};

export function ConsoAmendmentTraceModal({ prompt, onAction, onClose }: Props) {
  const isScope = prompt.kind === "amendment_scope";
  const actions = isScope ? (
    <>
      <button type="button" className="purchase-button purchase-button--ghost" onClick={() => onAction("include_trace_periods")}>Include periods in Conso</button>
      <button type="button" className="purchase-button purchase-button--primary" onClick={() => onAction("trace_only")}>Use only for amendment tracing</button>
    </>
  ) : (
    <>
      <button type="button" className="purchase-button purchase-button--ghost" onClick={() => onAction("continue_untraced")}>Continue without tracing</button>
      <button type="button" className="purchase-button purchase-button--primary" onClick={() => onAction("trace_amendments")}>Trace original periods</button>
    </>
  );

  return (
    <PurchaseRecoModal
      title={isScope ? "Use traced periods" : "Amendments need tracing"}
      subtitle={isScope
        ? "The original-period returns are available. Choose whether they affect amendment audit only or the full Conso."
        : "These amendments refer to original invoice periods outside the selected Conso range."}
      eyebrowText="GSTR 2B Conso Prologue"
      width="wide"
      onClose={onClose}
      actions={actions}
    >
      {isScope && prompt.periods?.length ? <div className="purchase-prologue-phase-pill">Periods: {prompt.periods.join(", ")}</div> : null}
      <div className="purchase-table-wrap purchase-prologue-table-wrap">
        <table className="purchase-table purchase-prologue-table">
          <thead><tr><th>Invoice</th><th>GSTIN</th><th>Supplier</th><th>Amendment period</th><th>Original period</th><th>Type</th><th>Review</th></tr></thead>
          <tbody>
            {prompt.items.map((item, index) => (
              <tr key={`${item.supplier_gstin}-${item.invoice_number}-${index}`}>
                <td>{item.invoice_number}</td>
                <td className="u-mono-code u-allow-select">{item.supplier_gstin}</td>
                <td>{item.supplier_name || "—"}</td>
                <td>{item.amendment_period}</td>
                <td>{item.original_period}</td>
                <td>{item.source}</td>
                <td>{item.cross_fy ? <span className="purchase-prologue-warning">Section 16(4) review</span> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </PurchaseRecoModal>
  );
}
