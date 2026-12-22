import { useCallback } from "react";
import { getReviewPage } from "../../reviewApi";
import type { PurchaseReviewSupplierGstinMappingRow, ReviewPhaseManifest } from "../../purchaseRecoRecords";
import { PurchaseRecoModal } from "./PurchaseRecoModal";
import { VirtualReviewTable } from "./VirtualReviewTable";

type PositionedRow = PurchaseReviewSupplierGstinMappingRow & { position: number; row_key: string };

type Props = {
  sessionId: string;
  manifest: ReviewPhaseManifest;
  phaseLabel: string;
  approvals: Record<string, string>;
  defaults: Record<string, string>;
  isBusy: boolean;
  onClose: () => void;
  onBack: () => void;
  onSkip: () => void;
  onApprovalsChange: (approvals: Record<string, string>) => void;
  onApply: () => void;
};

export function SupplierGstinMappingPhaseModal({
  sessionId, manifest, phaseLabel, approvals, defaults, isBusy, onClose, onBack, onSkip,
  onApprovalsChange, onApply,
}: Props) {
  const loadPage = useCallback(async (start: number, limit: number) => (
    await getReviewPage<PurchaseReviewSupplierGstinMappingRow>({
      sessionId, phaseId: manifest.phase_id, scope: manifest.scope, start, limit,
    })
  ).rows, [manifest.phase_id, manifest.scope, sessionId]);
  const selectedCount = Object.keys(approvals).length;

  function choose(key: string, gstin: string, selected: boolean) {
    const next = { ...approvals };
    if (selected) next[key] = gstin;
    else delete next[key];
    onApprovalsChange(next);
  }

  return <PurchaseRecoModal
    title="Missing or invalid supplier GSTINs"
    subtitle="These books supplier names match GSTR-2B supplier names at 90% or higher. Confirm whether they are the same supplier."
    width="wide"
    onClose={onClose}
    headerActions={<div className="purchase-prologue-modal__actions">
      <button type="button" className="purchase-button purchase-button--ghost" onClick={onSkip} disabled={isBusy}>Skip</button>
      <button type="button" className="purchase-button purchase-button--primary" onClick={onApply} disabled={isBusy}>Apply selections</button>
    </div>}
    actions={<button type="button" className="purchase-button purchase-button--ghost" onClick={onBack} disabled={isBusy}><span aria-hidden="true">&larr;</span> Back</button>}
  >
    <div className="purchase-prologue-phase-pill">{phaseLabel}</div>
    <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact">
      <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onApprovalsChange({ ...defaults, ...approvals })} disabled={isBusy}>Select suggested</button>
      <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => onApprovalsChange({})} disabled={isBusy || selectedCount === 0}>Clear All</button>
      <span title="Coming soon"><button type="button" className="purchase-button purchase-button--ghost purchase-button--small" disabled>Match threshold: 90%</button></span>
    </div>
    <VirtualReviewTable<PositionedRow>
      total={manifest.total_count}
      ariaLabel="Supplier GSTIN mappings"
      loadPage={loadPage}
      columns={<tr><th>Select</th><th>Name as per books</th><th>Name as per GSTR 2B</th><th>GSTIN</th></tr>}
      renderRow={(row) => {
        const key = row.books_supplier_key || row.row_key;
        const extraRows = (row.source_row_count ?? 1) - 1;
        const sourceRow = [row.source_type, `Row ${row.source_row}${extraRows > 0 ? ` (+${extraRows} more)` : ""}`].filter(Boolean).join(" · ");
        return <>
          <td>{!row.ambiguous && row.candidates[0] ? <input type="checkbox" className="ui-check__input" checked={approvals[key] === row.candidates[0].gstin} onChange={(event) => choose(key, row.candidates[0].gstin, event.target.checked)} aria-label={`Approve GSTIN for ${row.books_supplier_name}`} /> : null}</td>
          <td>{row.books_supplier_name}{row.gstin_issue && <div><small>{row.gstin_issue}{row.source_row != null && ` · ${sourceRow}`}</small></div>}</td>
          <td>{row.candidates.map((candidate, index) => <div key={`${candidate.gstin}-${candidate.supplier_name}`} className={`supplier-gstin-candidate${index < row.candidates.length - 1 ? " supplier-gstin-candidate--separated" : ""}`}>{candidate.supplier_name} <small>({candidate.similarity.toFixed(2)}%)</small></div>)}</td>
          <td className="u-mono-code u-allow-select">{row.ambiguous ? <div className="purchase-radio-stack purchase-radio-stack--supplier-gstin">
            {row.candidates.map((candidate, index) => <label key={candidate.gstin} className={`purchase-radio purchase-radio--supplier-gstin${index < row.candidates.length - 1 ? " purchase-radio--supplier-gstin-separated" : ""}`}><input type="radio" name={`supplier-gstin-${key}`} checked={approvals[key] === candidate.gstin} onChange={() => choose(key, candidate.gstin, true)} /> <span>{candidate.gstin}</span></label>)}
          </div> : row.candidates.map((candidate, index) => <div key={candidate.gstin} className={`supplier-gstin-candidate${index < row.candidates.length - 1 ? " supplier-gstin-candidate--separated" : ""}`}>{candidate.gstin}</div>)}</td>
        </>;
      }}
    />
  </PurchaseRecoModal>;
}
