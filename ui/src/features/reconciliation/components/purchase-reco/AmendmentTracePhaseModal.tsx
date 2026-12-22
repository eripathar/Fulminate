import { useCallback } from "react";
import { getReviewPage } from "../../reviewApi";
import type { ReviewPhaseManifest } from "../../purchaseRecoRecords";
import { PurchaseRecoModal } from "./PurchaseRecoModal";
import { VirtualReviewTable } from "./VirtualReviewTable";

type Row = { invoice_number: string; supplier_gstin: string; supplier_name?: string; amendment_period: string; original_period: string; source: string; cross_fy: boolean; position: number; row_key: string };
export function AmendmentTracePhaseModal({ sessionId, manifest, isBusy, onClose, onBack, onChoose, onImportFiles }: { sessionId: string; manifest: ReviewPhaseManifest; isBusy: boolean; onClose: () => void; onBack: () => void; onChoose: (action: "trace_amendments" | "continue_untraced") => void; onImportFiles?: () => Promise<void> }) {
  const loadPage = useCallback(async (start: number, limit: number) => (await getReviewPage<Row>({ sessionId, phaseId: manifest.phase_id, scope: manifest.scope, start, limit })).rows, [manifest.phase_id, manifest.scope, sessionId]);
  return <PurchaseRecoModal title="Amendments need tracing" width="wide" onClose={onClose} subtitle="These amendments refer to original invoice periods outside the selected reconciliation range." actions={<>
    <button type="button" className="purchase-button purchase-button--ghost" onClick={onBack}>Back</button>
    {onImportFiles && <button type="button" className="purchase-button purchase-button--ghost" disabled={isBusy} onClick={() => void onImportFiles()}>Add original-period JSONs</button>}
    <button type="button" className="purchase-button purchase-button--ghost" disabled={isBusy} onClick={() => onChoose("continue_untraced")}>Continue without tracing</button>
    <button type="button" className="purchase-button purchase-button--primary" disabled={isBusy} onClick={() => onChoose("trace_amendments")}>Trace original periods</button>
  </>}><VirtualReviewTable<Row> total={manifest.total_count} ariaLabel="Amendments requiring tracing" loadPage={loadPage} columns={<tr><th>Invoice</th><th>GSTIN</th><th>Supplier</th><th>Amendment period</th><th>Original period</th><th>Type</th><th>Review</th></tr>} renderRow={(row) => <><td>{row.invoice_number}</td><td className="u-mono-code">{row.supplier_gstin}</td><td>{row.supplier_name || "—"}</td><td>{row.amendment_period}</td><td>{row.original_period}</td><td>{row.source}</td><td>{row.cross_fy ? "Section 16 review" : "—"}</td></>} /></PurchaseRecoModal>;
}
