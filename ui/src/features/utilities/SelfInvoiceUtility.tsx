import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { openActivity } from "../../app/activity/activityApi";
import { FileSelector } from "../../shared/components/FileSelector";
import type { SelfInvoiceUtilityController } from "./useSelfInvoiceUtility";
import "../../styles/self-invoice-utility.css";

type SelfInvoiceUtilityProps = {
  utility: SelfInvoiceUtilityController;
};

export function SelfInvoiceUtility({ utility }: SelfInvoiceUtilityProps) {
  const busy = utility.isPreflighting || utility.isGenerating || utility.isCreatingTemplate;
  const issueCount = utility.preflight?.issueRows.length ?? 0;

  return (
    <div className="utilities-modal__body self-invoice-utility">
      <label className="utilities-modal__field">
        <span>RCM data workbook</span>
        <FileSelector
          ariaLabel="RCM self-invoice workbook"
          accept=".xlsx,.xls,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          allowedExtensions={[".xlsx", ".xls"]}
          files={utility.selection ? [{ id: "workbook", label: utility.selection.label }] : []}
          placeholder="Paste/drop one .xlsx workbook here"
          disabled={busy}
          loading={busy}
          browseOnDropzoneKeyboard={false}
          onBrowse={utility.browseWorkbookPaths}
          onUploadFiles={async (files) => {
            if (files.length !== 1) {
              utility.reportFileError("Select one .xlsx workbook.");
              return;
            }
            await utility.selectUpload(files[0]);
          }}
          onSelectExistingPath={async (path) => utility.selectPath(path)}
          onRemoveFile={utility.clearSelection}
          onError={utility.reportFileError}
          actionButton={{
            label: utility.isCreatingTemplate ? "Creating..." : "Get template",
            onClick: utility.createTemplate,
            disabled: busy,
          }}
        />
      </label>

      <label className="utilities-modal__field">
        <span>Save location</span>
        <input
          className="utilities-modal__input"
          type="text"
          value={utility.defaults?.defaultOutputDir ?? ""}
          readOnly
          aria-describedby="self-invoice-save-note"
        />
        <small id="self-invoice-save-note">Each run is stored in its own folder. The selected workbook is never changed.</small>
      </label>

      <div className="self-invoice-utility__options">
        <label className="utilities-modal__field">
          <span>PDF arrangement</span>
          <select
            className="utilities-modal__input"
            value={utility.pdfOutput}
            disabled={busy}
            onChange={(event) => utility.setPdfOutput(event.target.value as "separate" | "merged" | "both")}
          >
            <option value="separate">Separate PDFs</option>
            <option value="merged">One merged PDF</option>
            <option value="both">Separate and merged</option>
          </select>
        </label>
        <label className="utilities-modal__field">
          <span>Output engine</span>
          <select
            className="utilities-modal__input"
            value={utility.engine}
            disabled={busy}
            onChange={(event) => utility.setEngine(event.target.value as "reportlab" | "excel")}
          >
            <option value="reportlab">ReportLab PDF</option>
            <option value="excel">Microsoft Excel</option>
          </select>
        </label>
      </div>

      {utility.engine === "excel" ? (
        <div className="utilities-modal__warning">
          <AlertTriangle size={17} aria-hidden="true" />
          <span>Excel output requires desktop Microsoft Excel and may take longer.</span>
        </div>
      ) : null}

      <label className="utilities-modal__check">
        <input
          type="checkbox"
          checked={utility.mergeRepeatedRows}
          disabled={busy}
          onChange={(event) => utility.setMergeRepeatedRows(event.target.checked)}
        />
        <span>
          Merge repeated invoice numbers as multi-line invoices
          <small>Conflicting invoice-level fields remain blocked.</small>
        </span>
      </label>

      {utility.error ? <div className="utilities-modal__error" role="alert">{utility.error}</div> : null}

      {utility.preflight ? (
        <section className="self-invoice-utility__review" aria-live="polite">
          <div className="self-invoice-utility__summary">
            <span><strong>{utility.preflight.totalRows}</strong> rows</span>
            <span><strong>{utility.preflight.validRows}</strong> valid</span>
            <span><strong>{utility.preflight.warningRows}</strong> warning rows</span>
            <span><strong>{utility.preflight.errorRows}</strong> error rows</span>
          </div>

          {utility.preflight.blockingReasons.length ? (
            <div className="self-invoice-utility__blockers" role="alert">
              {utility.preflight.blockingReasons.map((reason) => (
                <p key={reason}><AlertTriangle size={14} aria-hidden="true" />{reason}</p>
              ))}
            </div>
          ) : (
            <p className="self-invoice-utility__ready">
              <CheckCircle2 size={15} aria-hidden="true" />
              Preflight passed. Review any warnings, then generate.
            </p>
          )}

          {utility.preflight.warnings.map((warning) => (
            <p className="self-invoice-utility__asset-warning" key={warning}>{warning}</p>
          ))}

          {issueCount ? (
            <div className="self-invoice-utility__issues" aria-label="Preflight issues">
              {utility.preflight.issueRows.map((row) => (
                <article key={`${row.rowNumber}-${row.invoiceNumber}`}>
                  <strong>Row {row.rowNumber} · {row.invoiceNumber || "No invoice number"}</strong>
                  {row.errors.map((message) => <p className="is-error" key={`error-${message}`}>{message}</p>)}
                  {row.warnings.map((message) => <p key={`warning-${message}`}>{message}</p>)}
                </article>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      {utility.result ? (
        <div className="utilities-modal__result" aria-live="polite">
          <p><strong>{utility.result.generated}</strong> generated · <strong>{utility.result.skipped}</strong> skipped</p>
          <small>{utility.result.outputPaths.length} output file(s) saved in the run folder.</small>
        </div>
      ) : null}

      <footer className="utilities-modal__actions">
        {utility.result ? (
          <button
            className="utilities-modal__secondary-button"
            type="button"
            onClick={() => void openActivity(utility.result!.activityId, "folder")}
          >
            Open folder
          </button>
        ) : null}
        <button
          className="utilities-modal__secondary-button"
          type="button"
          disabled={busy || !utility.selection || !utility.defaults}
          onClick={() => void utility.runPreflight()}
        >
          {utility.isPreflighting ? "Checking..." : utility.preflight ? "Run preflight again" : "Run preflight"}
        </button>
        {utility.preflight ? (
          <button
            className="utilities-modal__primary-button"
            type="button"
            disabled={busy || utility.preflight.blockingReasons.length > 0}
            onClick={() => void utility.generate()}
          >
            {utility.isGenerating ? "Generating invoices..." : "Generate invoices"}
          </button>
        ) : null}
      </footer>
    </div>
  );
}
