import { useCallback, useState } from "react";
import type { PurchaseReviewState } from "../../purchaseRecoRecords";
import { getReviewPage } from "../../reviewApi";
import { PurchaseRecoModal } from "./PurchaseRecoModal";
import { VirtualReviewTable } from "./VirtualReviewTable";

type Props = {
  reviewState: PurchaseReviewState;
  isBusy: boolean;
  title?: string;
  missingReturns?: { label?: string; onImport?: (state: PurchaseReviewState) => Promise<void>; canProceedPartial: boolean };
  onClose: () => void;
  onContinue: (state: PurchaseReviewState) => Promise<void>;
};

const LABELS: Record<string, string> = {
  taxable_value: "Taxable Value",
  total_tax: "Total Tax",
  igst: "IGST",
  cgst: "CGST",
  sgst: "SGST",
  cess: "Cess",
  invoice_value: "Invoice Value",
};

export function MinimalMatchingPhaseModal({ reviewState, isBusy, title = "Minimal Matching Mode", missingReturns, onClose, onContinue }: Props) {
  const [allowPartial, setAllowPartial] = useState(false);
  const [dateTolerance, setDateTolerance] = useState(reviewState.minimal_date_tolerance_days ?? 3);
  const [amountTolerances, setAmountTolerances] = useState<Record<string, number>>(
    reviewState.minimal_amount_tolerances ?? {},
  );
  const [strategy, setStrategy] = useState<"automatic" | "manual">(reviewState.minimal_candidate_strategy ?? "automatic");
  const [manualPairs, setManualPairs] = useState<Record<string, number>>(reviewState.minimal_manual_pairs ?? {});
  const decisions = (): PurchaseReviewState => ({
    ...reviewState,
    allow_missing_periods: missingReturns ? allowPartial : reviewState.allow_missing_periods,
    minimal_matching_enabled: true,
    minimal_date_tolerance_days: dateTolerance,
    minimal_amount_tolerances: amountTolerances,
    minimal_candidate_strategy: strategy,
    minimal_manual_pairs: strategy === "manual" ? manualPairs : {},
  });
  const groups = reviewState.minimal_ambiguous_groups ?? [];
  const manifest = (reviewState.review_phases ?? []).find((item) => item.phase_id === "minimal_candidates");
  const loadPage = useCallback(async (start: number, limit: number) => {
    if (!reviewState.review_session_id || !manifest) return [];
    return (await getReviewPage<NonNullable<PurchaseReviewState["minimal_ambiguous_groups"]>[number]>({
      sessionId: reviewState.review_session_id,
      phaseId: manifest.phase_id,
      scope: manifest.scope,
      start,
      limit,
    })).rows;
  }, [manifest, reviewState.review_session_id]);

  return (
    <PurchaseRecoModal title={title} width="wide" onClose={onClose}>
      {missingReturns && (
        <section className="purchase-section-card">
          <h3>Missing source periods</h3>
          <p className="purchase-review-note">Missing GSTR 2B Json for {reviewState.missing_period_plan?.labels}.</p>
          {missingReturns.onImport && (
            <button type="button" className="purchase-button purchase-button--ghost" disabled={isBusy}
              onClick={() => void missingReturns.onImport?.(decisions())}>{missingReturns.label ?? "Import missing returns"}</button>
          )}
          {missingReturns.canProceedPartial && (
            <label className="purchase-radio">
              <input type="checkbox" checked={allowPartial} disabled={isBusy} onChange={(event) => setAllowPartial(event.target.checked)} />
              <span>Continue with partial periods</span>
            </label>
          )}
        </section>
      )}
      <p className="purchase-review-note purchase-prologue-warning">
        Standard mandatory columns are missing: {(reviewState.minimal_missing_columns ?? []).join(", ")}.
        Reconciliation will use only the indicators present in this register.
      </p>
      {reviewState.minimal_date_missing ? (
        <p className="purchase-review-note purchase-prologue-warning">
          Invoice Date is unavailable. Amount-only matching can produce false matches.
        </p>
      ) : null}
      {(reviewState.minimal_skipped_source_rows ?? []).length > 0 ? (
        <p className="purchase-review-note">
          Rows without any monetary indicator will be skipped: {(reviewState.minimal_skipped_source_rows ?? []).join(", ")}.
        </p>
      ) : null}

      {!reviewState.minimal_date_missing ? (
        <label className="purchase-field">
          <span>Date tolerance (days)</span>
          <input type="number" min={0} value={dateTolerance} onChange={(event) => setDateTolerance(Math.max(0, Number(event.target.value) || 0))} />
        </label>
      ) : null}

      <div className="purchase-settings-grid">
        {Object.entries(amountTolerances).map(([key, value]) => (
          <label className="purchase-field" key={key}>
            <span>{LABELS[key] ?? key} tolerance (₹)</span>
            <input
              type="number"
              min={0}
              step="0.01"
              value={value}
              onChange={(event) => setAmountTolerances((current) => ({ ...current, [key]: Math.max(0, Number(event.target.value) || 0) }))}
            />
          </label>
        ))}
      </div>

      {(groups.length > 0 || (manifest?.total_count ?? 0) > 0) ? (
        <section className="purchase-section-card">
          <h3>Multiple candidate handling</h3>
          <label><input type="radio" checked={strategy === "automatic"} onChange={() => setStrategy("automatic")} /> Automatic best match; tied candidates remain unmatched</label>
          <label><input type="radio" checked={strategy === "manual"} onChange={() => setStrategy("manual")} /> Select candidates manually</label>
          {strategy === "manual" && manifest ? <VirtualReviewTable
            total={manifest.total_count}
            ariaLabel="Minimal matching candidates"
            loadPage={loadPage}
            columns={<tr><th>Register row</th><th>Candidate</th></tr>}
            renderRow={(group) => <>
              <td>{group.source_row} {group.invoice_number ? `\u00b7 ${group.invoice_number}` : ""}</td>
              <td><select
                value={manualPairs[String(group.source_row)] ?? ""}
                aria-label={`Match candidate for row ${group.source_row}`}
                onChange={(event) => setManualPairs((current) => ({ ...current, [String(group.source_row)]: Number(event.target.value) }))}
              >
                <option value="">Leave unmatched</option>
                {group.candidates.map((candidate) => <option key={candidate.portal_index} value={candidate.portal_index}>
                  {candidate.invoice_number || "No invoice no."} · {candidate.invoice_date || "No date"} · ₹{candidate.invoice_value ?? candidate.taxable_value ?? candidate.total_tax ?? 0}
                </option>)}
              </select></td>
            </>}
          /> : strategy === "manual" ? groups.map((group) => (
            <label className="purchase-field" key={group.source_row}>
              <span>Register row {group.source_row} {group.invoice_number ? `· ${group.invoice_number}` : ""}</span>
              <select
                value={manualPairs[String(group.source_row)] ?? ""}
                onChange={(event) => setManualPairs((current) => ({ ...current, [String(group.source_row)]: Number(event.target.value) }))}
              >
                <option value="">Leave unmatched</option>
                {group.candidates.map((candidate) => (
                  <option key={candidate.portal_index} value={candidate.portal_index}>
                    {candidate.invoice_number || "No invoice no."} · {candidate.invoice_date || "No date"} · ₹{candidate.invoice_value ?? candidate.taxable_value ?? candidate.total_tax ?? 0}
                  </option>
                ))}
              </select>
            </label>
          )) : null}
        </section>
      ) : null}

      <div className="purchase-prologue-modal__actions">
        <button type="button" className="purchase-button" onClick={onClose} disabled={isBusy}>Cancel Import</button>
        <button
          type="button"
          className="purchase-button purchase-button--primary"
          disabled={isBusy || Boolean(missingReturns && !allowPartial)}
          onClick={() => void onContinue(decisions())}
        >
          Proceed with Minimal Matching
        </button>
      </div>
    </PurchaseRecoModal>
  );
}
