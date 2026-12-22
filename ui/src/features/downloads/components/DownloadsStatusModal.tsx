import type { RefObject } from "react";
import { createPortal } from "react-dom";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";

type DownloadsStatusModalProps = {
  downloadButtonRef?: RefObject<HTMLButtonElement | null>;
  title: string;
  message: string;
  isRunning: boolean;
  isCancelling: boolean;
  canCancel?: boolean;
  completedBatches: number;
  totalBatches: number;
  filesDownloaded: number;
  stats: {
    downloaded: number;
    skippedExisting: number;
    skipped?: number;
    overwritten: number;
    failed: number;
  };
  errors: string[];
  itemResults: Record<string, {
    item: string;
    period: string;
    columnKey: string;
    status: string;
    attempt: number;
    source: string;
    message: string;
    error: string;
  }>;
  activeDownload?: {
    returnKeys: string[];
    periods: string[];
    status: "running" | "background";
  };
  onClose: () => void;
  onMinimise?: () => void;
  onCancel: () => void;
  onKeepActiveDownload?: () => void;
  onReplaceActiveDownload?: () => void;
  filingPrompt?: { message: string; retrySave?: boolean };
  filingReplyBusy?: boolean;
  onFilingDecision?: (download: boolean) => void;
};

const itemLabels: Record<string, string> = {
  GSTR1_zip: "GSTR-1 ZIP",
  GSTR1_pdf: "GSTR-1 PDF",
  GSTR1_json: "GSTR-1 JSON",
  GSTR2A_json: "GSTR-2A JSON",
  GSTR2B_json: "GSTR-2B JSON",
  GSTR2B_excel: "GSTR-2B Excel",
  GSTR3B_pdf: "GSTR-3B PDF",
  GSTR3B_json: "GSTR-3B JSON",
  GSTR3B_sysgen_pdf: "GSTR-3B SysGen PDF",
  GSTR2X_pdf: "TDS/TCS PDF",
  ECL: "Electronic Cash Ledger",
  ECRL: "Electronic Credit Ledger",
  ECRR: "Electronic Credit Reversal and Reclaimed Ledger",
};

const periodFormatter = new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" });

function periodLabel(period: string) {
  const match = /^(0[1-9]|1[0-2])(\d{4})$/.exec(period);
  return match ? periodFormatter.format(new Date(Number(match[2]), Number(match[1]) - 1, 1)) : period;
}

function itemLabel(item: { columnKey: string; period: string }) {
  return [itemLabels[item.columnKey] ?? "Selected download", periodLabel(item.period)].filter(Boolean).join(" · ");
}

function displayError(message: string) {
  const detail = message.trim();
  return /^Playwright download was not verified\.?$/i.test(detail)
    ? "Fulminate couldn’t verify the downloaded file."
    : detail;
}

export function DownloadsStatusModal({
  downloadButtonRef,
  title,
  message,
  isRunning,
  isCancelling,
  canCancel = true,
  completedBatches,
  totalBatches,
  filesDownloaded,
  stats,
  errors,
  itemResults,
  activeDownload,
  onClose,
  onMinimise,
  onCancel,
  onKeepActiveDownload,
  onReplaceActiveDownload,
  filingPrompt,
  filingReplyBusy,
  onFilingDecision,
}: DownloadsStatusModalProps) {
  const isReplacementPrompt = Boolean(activeDownload);
  const modalRef = useModalAccessibility<HTMLElement>({
    onClose, closeOnEscape: Boolean(filingPrompt && !filingReplyBusy && !isCancelling) || (!isRunning && !isReplacementPrompt),
    fallbackFocusRef: downloadButtonRef,
  });
  const items = Object.values(itemResults);
  const failedItems = items.filter((item) => item.status === "failed");
  const unavailableItems = items.filter((item) => item.status === "unavailable");
  const pendingItems = items.filter((item) => item.status === "pending");
  const unstartedItems = items.filter((item) => item.status === "queued" || item.status === "running");
  const processedItems = items.length - unstartedItems.length;
  const activeReturnLabel = activeDownload
    ? [...new Set(activeDownload.returnKeys.map((key) => itemLabels[key] ?? "Selected return"))].join(", ") || "Selected return"
    : "";
  const activePeriodsLabel = activeDownload
    ? activeDownload.periods.map(periodLabel).join(", ")
    : "";

  const failures = failedItems.map((item) => ({
    item,
    reason: displayError(item.error || item.message) || "The download failed.",
  }));
  const failureReasons = new Set(failures.map(({ reason }) => reason));
  const jobErrors = [...new Set(errors.map(displayError))].filter((error) => error && !failureReasons.has(error));
  const statusMessage = displayError(filingPrompt?.message ?? message)
    .replace("Downloading through Playwright", "Downloading from GST");
  const repeatError = !isRunning && (failureReasons.has(statusMessage) || jobErrors.includes(statusMessage));

  return createPortal(
    <div className="downloads-modal-shell downloads-status-shell" role="presentation">
      <section
        ref={modalRef}
        aria-labelledby="downloads-status-title"
        aria-modal="true"
        className="downloads-modal"
        role="dialog"
        tabIndex={-1}
      >
        <header className="downloads-modal__header">
          <h2 id="downloads-status-title">{title}</h2>
          <button
            className="ghost-button"
            disabled={(isRunning && !filingPrompt) || filingReplyBusy || isCancelling}
            type="button"
            onClick={onClose}
          >
            {isReplacementPrompt ? "Keep running" : "Close"}
          </button>
        </header>

        <div className="downloads-modal__body" role="region" aria-label="Download details" tabIndex={0}>
          <ul className="downloads-status-counts" aria-label="Download results">
            <li><strong>{stats.downloaded}</strong> downloaded</li>
            {stats.overwritten > 0 && <li><strong>{stats.overwritten}</strong> overwritten</li>}
            {filesDownloaded > 0 && filesDownloaded !== stats.downloaded + stats.overwritten && (
              <li><strong>{filesDownloaded}</strong> files saved</li>
            )}
            {stats.skippedExisting > 0 && <li><strong>{stats.skippedExisting}</strong> existing files skipped</li>}
            {Boolean(stats.skipped) && <li><strong>{stats.skipped}</strong> skipped</li>}
            {stats.failed > 0 && <li><strong>{stats.failed}</strong> failed</li>}
            {unavailableItems.length > 0 && <li><strong>{unavailableItems.length}</strong> unavailable</li>}
            {pendingItems.length > 0 && <li><strong>{pendingItems.length}</strong> pending at GST</li>}
            {!isRunning && unstartedItems.length > 0 && <li><strong>{unstartedItems.length}</strong> unfinished</li>}
          </ul>
          {!repeatError && (
            <p className="downloads-modal__message" role="status">
              {statusMessage}{!filingPrompt && isRunning && totalBatches > 0 ? ` · ${completedBatches}/${totalBatches} batches finished` : ""}
              {!filingPrompt && isRunning && items.length > 0 ? ` · ${processedItems} of ${items.length} items processed` : ""}
            </p>
          )}
          {activeDownload ? (
            <div className="downloads-modal__active-download">
              <strong>{activeReturnLabel}</strong>
              <span>{activePeriodsLabel || "Selected period"}</span>
              <p>{isCancelling ? "Stop requested. Waiting for the GST portal resource to be released." : activeDownload.status === "background" ? "Waiting for portal generation." : "Running on the GST portal."}</p>
            </div>
          ) : null}
          {(jobErrors.length > 0 || failures.length > 0) && (
            <ul className="downloads-modal__errors downloads-status-errors" aria-label="Download issues">
              {failures.map(({ item, reason }) => (
                <li key={item.item}><strong>{itemLabel(item)}</strong><p>{reason}</p></li>
              ))}
              {jobErrors.map((error) => <li key={error}><p>{error}</p></li>)}
            </ul>
          )}
          {unavailableItems.length > 0 && (
            <ul className="downloads-modal__errors downloads-status-errors" aria-label="Unavailable downloads">
              {unavailableItems.map((item) => (
                <li key={item.item}><strong>{itemLabel(item)}</strong><p>{item.message || "This format is unavailable."}</p></li>
              ))}
            </ul>
          )}
          {!isRunning && pendingItems.length ? (
            <details>
              <summary>Pending at GST</summary>
              <ul>{pendingItems.map((item) => <li key={item.item}>{itemLabel(item)}</li>)}</ul>
            </details>
          ) : null}
          {!isRunning && unstartedItems.length ? (
            <details>
              <summary>Unfinished items</summary>
              <ul>{unstartedItems.map((item) => <li key={item.item}>{itemLabel(item)}</li>)}</ul>
            </details>
          ) : null}
        </div>
        {activeDownload ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" disabled={isCancelling} type="button" onClick={onKeepActiveDownload}>
              Keep running
            </button>
            <button className="downloads-modal__replace-button" disabled={isCancelling} type="button" onClick={onReplaceActiveDownload}>
              {isCancelling ? "Stopping..." : "Stop and start new download"}
            </button>
          </footer>
        ) : isRunning ? (
          <footer className="downloads-modal__footer">
            {filingPrompt ? <>
              <button className="ghost-button" disabled={filingReplyBusy || isCancelling} type="button" onClick={() => onFilingDecision?.(false)}>Skip this period</button>
              <button className="downloads-modal__replace-button" disabled={filingReplyBusy || isCancelling} type="button" onClick={() => onFilingDecision?.(true)}>{filingPrompt.retrySave ? "Retry save" : "Download anyway"}</button>
            </> : onMinimise ? <button className="ghost-button" type="button" onClick={onMinimise}>Minimise</button> : null}
            <button className="ghost-button" disabled={isCancelling || !canCancel} type="button" onClick={onCancel}>
              {isCancelling ? "Stopping..." : "Stop"}
            </button>
          </footer>
        ) : null}
      </section>
    </div>,
    document.body,
  );
}
