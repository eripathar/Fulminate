import { AlertTriangle, CheckCircle2, FileSpreadsheet, FolderOpen } from "lucide-react";
import type { ConsoJobStatus, ConsoReturnType } from "../consoRecords";
import { formatGstPeriodSegments } from "../../../shared/utils/monthPeriodParser";
import { isRemoteBrowser } from "../../../api/runtimeMode";
import { WorkflowResultModal } from "../../reconciliation/components/purchase-reco/PurchaseRecoStatusModal";

type ConsoRunModalProps = {
  job: ConsoJobStatus | null;
  failureMessage?: string;
  onClose: () => void;
  onOpenFile: () => void;
  onOpenFolder: () => void;
};

const OUTPUT_LABELS: Record<ConsoReturnType, string> = {
  GSTR1: "GSTR 1 Consolidated",
  GSTR2B: "GSTR 2B Consolidated",
  GSTR3B: "GSTR 3B Consolidated",
};

function PeriodLine({ label, periods, tone }: { label: string; periods: string[]; tone: "success" | "danger" }) {
  return (
    <div className={`conso-result__period-line conso-result__period-line--${tone}`}>
      {tone === "success" ? <CheckCircle2 aria-hidden="true" /> : <AlertTriangle aria-hidden="true" />}
      <strong>{label}</strong>
      <span>{formatGstPeriodSegments(periods)}</span>
    </div>
  );
}

export function ConsoRunModal({ job, failureMessage, onClose, onOpenFile, onOpenFolder }: ConsoRunModalProps) {
  const result = job?.result;
  const outputLabel = OUTPUT_LABELS[result?.returnType ?? "GSTR1"];
  const missingEntries = Object.entries(result?.periodSummary?.missingBySource ?? {})
    .filter(([, periods]) => periods.length > 0);
  const reviewPeriods = result?.periodSummary?.reviewPeriods ?? [];
  const mismatchPeriods = result?.periodSummary?.mismatchPeriods ?? [];
  const mismatchAndReview = mismatchPeriods.filter((period) => reviewPeriods.includes(period));
  const mismatchOnly = mismatchPeriods.filter((period) => !reviewPeriods.includes(period));
  const reviewOnly = reviewPeriods.filter((period) => !mismatchPeriods.includes(period));
  const cancelled = Boolean(result?.cancelled);
  const failed = Boolean(failureMessage) || job?.status === "error";
  const warnings = result?.warnings ?? [];
  const errorMessage = failureMessage || job?.errors.find((error) => error.trim());
  const title = failed ? "Consolidation failed" : cancelled ? "Consolidation cancelled" : !result?.outputPath ? "No consolidation file created" : warnings.length ? "Consolidation complete with warnings" : "Consolidation complete";

  return (
    <WorkflowResultModal
      title={title}
      onClose={onClose}
      actions={(
        <>
          <button className="purchase-button purchase-button--ghost" type="button" onClick={onClose}>Close</button>
          {result?.outputPath && !cancelled ? <button className="purchase-button purchase-button--primary" type="button" onClick={onOpenFile}>
            <FileSpreadsheet aria-hidden="true" /> {isRemoteBrowser() ? "Download" : "Open File"}
          </button> : null}
          {result?.outputPath && !cancelled && !isRemoteBrowser() ? <button className="purchase-button purchase-button--primary" type="button" onClick={onOpenFolder}>
            <FolderOpen aria-hidden="true" /> Open Folder
          </button> : null}
        </>
      )}
    >
      {failed ? <p className="purchase-status-card__line">{errorMessage || "Consolidation could not complete. Review the selected inputs and try again."}</p> : null}
      {cancelled ? <p className="purchase-status-card__line">No consolidated file was created.</p> : null}
      {result?.outputPath ? (
        <div className="conso-result__file">
          <FileSpreadsheet aria-hidden="true" />
          <strong>{outputLabel}</strong>
        </div>
      ) : null}
      {!cancelled && !failed && warnings.length ? (
        <section className="conso-result__periods" aria-label="Warnings">
          <div className="conso-result__missing">
            <div className="conso-result__missing-title"><AlertTriangle aria-hidden="true" /><strong>Warnings</strong></div>
            <div className="conso-result__warning-copy">{warnings.map((warning, index) => <p key={index}>{warning.period ? `${formatGstPeriodSegments([warning.period])}: ` : ""}{warning.message}</p>)}<p>See 2B_Diagnostics in the workbook for details.</p></div>
          </div>
        </section>
      ) : null}
      {result?.periodSummary && (result.periodSummary.matchPeriods.length || mismatchPeriods.length || reviewPeriods.length || missingEntries.length) ? (
        <section className="conso-result__periods" aria-label="Validation period results">
          {result.periodSummary.matchPeriods.length ? <PeriodLine label="Match periods" periods={result.periodSummary.matchPeriods} tone="success" /> : null}
          {mismatchOnly.length ? <PeriodLine label="Mismatch periods" periods={mismatchOnly} tone="danger" /> : null}
          {mismatchAndReview.length ? <PeriodLine label="Mismatch + Review needed" periods={mismatchAndReview} tone="danger" /> : null}
          {reviewOnly.length ? <PeriodLine label="Review needed" periods={reviewOnly} tone="danger" /> : null}
          {missingEntries.length ? (
            <div className="conso-result__missing">
              <div className="conso-result__missing-title">
                <AlertTriangle aria-hidden="true" />
                <strong>Missing on one side</strong>
              </div>
              {missingEntries.map(([source, periods]) => (
                <div className="conso-result__missing-line" key={source}>
                  <span>{source}</span>
                  <strong>{formatGstPeriodSegments(periods)}</strong>
                </div>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}
    </WorkflowResultModal>
  );
}
