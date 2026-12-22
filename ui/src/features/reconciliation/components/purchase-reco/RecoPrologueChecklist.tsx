import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import type { PurchaseReviewMissingPlan } from "../../purchaseRecoRecords";
import { PurchaseRecoModal } from "./PurchaseRecoModal";
import type {
  RecoProloguePhase,
  RecoProloguePhaseStatus,
} from "./useRecoPrologueController";

type Props = {
  config: BooksRecoUiConfig;
  activePhaseCount: number;
  actionError: string;
  canDownloadMissing: boolean;
  canImportMissing: boolean;
  canProceedPartial: boolean;
  downloadMissingDisabledReason: string;
  expiryWarning: string;
  hasMissingPeriods: boolean;
  isBusy: boolean;
  missingAction: "download_missing" | "continue_partial";
  missingPlan?: PurchaseReviewMissingPlan;
  phaseCount: (phase: RecoProloguePhase) => number;
  phaseStatuses: Record<RecoProloguePhase, RecoProloguePhaseStatus>;
  primaryActionLabel: string;
  onClose: () => void;
  onImportMissingFolder?: () => Promise<void>;
  importMissingLabel?: string;
  onSetMissingAction: (action: "download_missing" | "continue_partial") => void;
  onStartPhase: (phase: RecoProloguePhase) => void;
  onSubmit: () => void;
};

const PHASE_CARDS: Array<{
  phase: RecoProloguePhase;
  title: string;
  description: string;
  action: string;
}> = [
  {
    phase: "amendment_trace",
    title: "Amendments need tracing",
    description: "Trace original return periods before matching final 2B values.",
    action: "Review amendments >",
  },
  {
    phase: "supplier_gstin_mapping",
    title: "Missing or invalid supplier GSTINs",
    description: "Confirm books supplier names that match GSTR-2B supplier names at 90% or higher.",
    action: "Review supplier mappings >",
  },
  {
    phase: "debit_note_sign",
    title: "Debit notes found in Purchase Books.",
    description: "Treat them as credit notes to reconcile with GSTR 2B?",
    action: "Review debit notes >",
  },
  {
    phase: "grouping",
    title: "Multi-Row Invoice Grouping",
    description: "Same invoice number for a GSTIN or party name spanning multiple rows can be combined.",
    action: "Group first, then handle negatives >",
  },
  {
    phase: "negative",
    title: "Negative Rows",
    description: "Review negative values and mark selected rows as credit notes when needed.",
    action: "Negative first, then handle grouping >",
  },
  {
    phase: "missing_invoice_value",
    title: "Invoice values missing",
    description: "Invoice values missing: Compute from Taxable + Taxes? (recommended for best matching)",
    action: "Review and compute invoice values >",
  },
  {
    phase: "tax_basis",
    title: "Total Tax conflicts",
    description: "Select whether Total Tax or tax heads should be used for matching.",
    action: "Review tax basis >",
  },
];

export function RecoPrologueChecklist(props: Props) {
  const {
    config, activePhaseCount, actionError, canDownloadMissing, canImportMissing,
    canProceedPartial, downloadMissingDisabledReason, expiryWarning, hasMissingPeriods,
    isBusy, missingAction, missingPlan, phaseCount, phaseStatuses, primaryActionLabel,
    onClose, onImportMissingFolder, importMissingLabel = "Import missing returns from folder", onSetMissingAction, onStartPhase, onSubmit,
  } = props;
  return (
    <PurchaseRecoModal
      title="Reco Prologue"
      width="wide"
      className="purchase-modal--prologue-checklist"
      showEyebrow={false}
      onClose={onClose}
      actions={activePhaseCount === 0 ? <>
        <button type="button" className="purchase-button purchase-button--ghost" onClick={onClose}>Cancel</button>
        <button type="button" className="purchase-button purchase-button--primary" onClick={onSubmit} disabled={isBusy}>{primaryActionLabel}</button>
      </> : undefined}
    >
      <div className="purchase-prologue-checklist">
        <p className="purchase-review-note purchase-prologue-checklist__intro">Handle these before reconciliation begins. Click a card to start.</p>
        {expiryWarning ? <p className="purchase-review-note">{expiryWarning}</p> : null}
        {actionError ? <div className="purchase-inline-error">{actionError}</div> : null}
        {hasMissingPeriods ? <section className="purchase-section-card purchase-prologue-checklist__missing">
          <div className="purchase-section-card__header"><h3>Missing source periods</h3></div>
          <p className="purchase-review-note">Missing {missingPlan?.return_label || config.portalNameLabel} for: {missingPlan?.labels || ""}</p>
          {onImportMissingFolder && canImportMissing ? <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => void onImportMissingFolder()} disabled={isBusy}>{importMissingLabel}</button> : null}
          <div className="purchase-radio-stack">
            {canDownloadMissing ? <label className="purchase-radio"><input type="radio" name="missingAction" checked={missingAction === "download_missing"} disabled={Boolean(downloadMissingDisabledReason)} onChange={() => onSetMissingAction("download_missing")} /><span>Download missing periods first</span></label> : null}
            {canProceedPartial ? <label className="purchase-radio"><input type="radio" name="missingAction" checked={missingAction === "continue_partial"} onChange={() => onSetMissingAction("continue_partial")} /><span>Continue with partial periods</span></label> : null}
          </div>
          {downloadMissingDisabledReason ? <p className="purchase-review-note">{downloadMissingDisabledReason}</p> : null}
        </section> : null}
        {PHASE_CARDS.map((card) => phaseCount(card.phase) > 0 ? (
          <section key={card.phase} className={`purchase-prologue-card${phaseStatuses[card.phase] !== "pending" ? " purchase-prologue-card--done" : ""}`}>
            <div className="purchase-prologue-card__copy"><h3>{card.title}</h3><p>{card.description}</p></div>
            <button type="button" className="purchase-button purchase-button--primary" disabled={phaseStatuses[card.phase] !== "pending" || isBusy} onClick={() => onStartPhase(card.phase)}>
              {phaseStatuses[card.phase] === "pending" ? card.action : "\u2713 Done"}
            </button>
          </section>
        ) : null)}
        {activePhaseCount > 0 ? <button type="button" className="purchase-prologue-skip-all" onClick={onSubmit} disabled={isBusy}>{Object.values(phaseStatuses).includes("applied") ? "Run with completed review steps" : "Don't handle anything, it is what it is"}</button> : null}
      </div>
    </PurchaseRecoModal>
  );
}
