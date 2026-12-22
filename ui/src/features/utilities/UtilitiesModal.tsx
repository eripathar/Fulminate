import { AlertTriangle, ArrowLeft, Equal, KeyRound, ReceiptText, Table, X } from "lucide-react";
import { useRef, useState } from "react";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { openActivity } from "../../app/activity/activityApi";
import { FileSelector } from "../../shared/components/FileSelector";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { SelfInvoiceUtility } from "./SelfInvoiceUtility";
import { CompareFilesUtility } from "./CompareFilesUtility";
import { useCompareFilesUtility } from "./useCompareFilesUtility";
import { usePdfPasswordUtility } from "./usePdfPasswordUtility";
import { useSelfInvoiceUtility } from "./useSelfInvoiceUtility";
import { Gstr9WorkbookForm } from "../welcome/Gstr9WorkbookScreen";
import { useGstr9Workbook } from "../welcome/useGstr9Workbook";
import "../../styles/utilities-modal.css";

type UtilitiesModalProps = {
  onClose: () => void;
};

export function UtilitiesModal({ onClose }: UtilitiesModalProps) {
  const generationRef = useRef(0);
  const [view, setView] = useState<"chooser" | "pdf-password" | "self-invoice" | "compare-files" | "gstr9-workbook">("chooser");
  const utility = usePdfPasswordUtility({ active: view === "pdf-password", generationRef });
  const selfInvoice = useSelfInvoiceUtility({ active: view === "self-invoice", generationRef });
  const compareFiles = useCompareFilesUtility({ active: view === "compare-files", generationRef });
  const workbook = useGstr9Workbook();
  const preventClose = selfInvoice.isGenerating || workbook.busy;
  const failures = utility.result?.results.filter((item) => item.status === "failed") ?? [];
  const openLabel = utility.result?.openTarget === "file"
    ? "Open file"
    : utility.result?.folderCount && utility.result.folderCount > 1
      ? "Open folders"
      : "Open folder";

  const modalRef = useModalAccessibility<HTMLElement>({
    onClose: handleClose,
    closeOnEscape: !preventClose,
    enabled: !utility.confirmSpaces,
  });
  const confirmSpacesRef = useModalAccessibility<HTMLElement>({
    enabled: Boolean(utility.confirmSpaces),
    closeOnEscape: false,
  });

  function handleClose() {
    if (preventClose) return;
    generationRef.current += 1;
    utility.reset();
    selfInvoice.reset();
    compareFiles.reset();
    onClose();
  }

  return (
    <div
      className="utilities-modal__backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) handleClose();
      }}
    >
      <section
        ref={modalRef}
        className="utilities-modal glass-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="utilities-modal-title"
        tabIndex={-1}
      >
        <div className="glass-panel__shine" />
        <header className="utilities-modal__header">
          <div className="utilities-modal__title-row">
            {view !== "chooser" ? (
              <button
                className="utilities-modal__icon-button"
                type="button"
                aria-label="Back to utilities"
                disabled={preventClose}
                onClick={() => {
                  utility.reset();
                  selfInvoice.reset();
                  compareFiles.reset();
                  setView("chooser");
                }}
              >
                <ArrowLeft size={18} aria-hidden="true" />
              </button>
            ) : null}
            <div>
              <h2 id="utilities-modal-title">
                {view === "chooser"
                  ? "Utilities"
                  : view === "pdf-password"
                    ? "Remove passwords from PDF"
                    : view === "self-invoice"
                      ? "RCM Self-invoices"
                      : view === "gstr9-workbook" ? "GSTR-9 & 9C workbook" : "Compare Files"}
              </h2>
            </div>
          </div>
          <button
            className="utilities-modal__icon-button utilities-modal__close-button"
            type="button"
            aria-label="Close utilities"
            disabled={preventClose}
            onClick={handleClose}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </header>

        {view === "chooser" ? (
          <div className="utilities-modal__chooser">
            <button className="utilities-modal__tool-card" type="button" onClick={() => setView("pdf-password")}>
              <span className="utilities-modal__tool-icon"><KeyRound size={22} aria-hidden="true" /></span>
              <span>
                <strong>Remove passwords from PDF</strong>
                <small>Unlock one or more PDFs using the same password.</small>
              </span>
            </button>
            <button className="utilities-modal__tool-card" type="button" onClick={() => setView("self-invoice")}>
              <span className="utilities-modal__tool-icon"><ReceiptText size={22} aria-hidden="true" /></span>
              <span>
                <strong>RCM Self-invoices</strong>
                <small>Validate an Excel workbook and generate self-invoice PDFs.</small>
              </span>
            </button>
            <button className="utilities-modal__tool-card" type="button" onClick={() => setView("compare-files")}>
              <span className="utilities-modal__tool-icon"><Equal size={22} aria-hidden="true" /></span>
              <span>
                <strong>Compare files</strong>
                <small>Check whether two files are exactly the same by cryptographic hash.</small>
              </span>
            </button>
            {!isRemoteBrowser() && <button className="utilities-modal__tool-card" type="button" onClick={() => setView("gstr9-workbook")}>
              <span className="utilities-modal__tool-icon"><Table size={22} aria-hidden="true" /></span>
              <span>
                <strong>GSTR-9 &amp; 9C workbook</strong>
                <small>Generate FY 2025-26 workings from two GSTR-9 PDFs.</small>
              </span>
            </button>}
          </div>
        ) : view === "self-invoice" ? (
          <SelfInvoiceUtility utility={selfInvoice} />
        ) : view === "compare-files" ? (
          <CompareFilesUtility utility={compareFiles} />
        ) : view === "gstr9-workbook" ? (
          <div className="utilities-modal__body">
            <Gstr9WorkbookForm workbook={workbook} />
          </div>
        ) : (
          <div className="utilities-modal__body">
            <label className="utilities-modal__field">
              <span>PDF files</span>
              <FileSelector
                ariaLabel="PDF files"
                accept=".pdf,application/pdf"
                allowedExtensions={[".pdf"]}
                files={utility.selections}
                placeholder="Paste/drop one or more PDF files here"
                disabled={utility.isProcessing}
                loading={utility.isProcessing}
                multiple
                multiline
                maxVisibleRows={3}
                browseOnDropzoneKeyboard={false}
                onBrowse={utility.browsePdfPaths}
                onUploadFiles={utility.addUploads}
                onSelectExistingPath={async (path) => utility.addPath(path)}
                onRemoveFile={(id) => {
                  utility.setSelections((current) => current.filter((item) => item.id !== id));
                  utility.setResult(null);
                  utility.setError("");
                }}
                onError={utility.setError}
              />
            </label>

            <label className="utilities-modal__field">
              <span>Password</span>
              <input
                className="utilities-modal__input"
                type="text"
                value={utility.password}
                disabled={utility.isProcessing}
                autoComplete="off"
                onChange={(event) => utility.setPassword(event.target.value)}
                placeholder="Enter the common PDF password"
              />
            </label>

            <label className="utilities-modal__field">
              <span>{utility.replaceOriginals ? "Original file location(s)" : "Save location"}</span>
              <span className="utilities-modal__location-row">
                <input
                  className="utilities-modal__input"
                  type="text"
                  value={utility.replaceOriginals ? utility.originalLocation : utility.outputDir}
                  readOnly={utility.replaceOriginals}
                  disabled={utility.isProcessing}
                  onChange={(event) => utility.setOutputDir(event.target.value)}
                />
                {utility.canBrowseOutputFolder && !utility.replaceOriginals ? (
                  <button className="utilities-modal__secondary-button" type="button" disabled={utility.isProcessing} onClick={() => void utility.browseOutputFolder()}>
                    Browse
                  </button>
                ) : null}
              </span>
            </label>

            <label className={`utilities-modal__check${!utility.canReplace ? " utilities-modal__check--disabled" : ""}`}>
              <input
                type="checkbox"
                checked={utility.replaceOriginals}
                disabled={!utility.canReplace || utility.isProcessing}
                onChange={(event) => utility.setReplaceOriginals(event.target.checked)}
              />
              <span>
                Replace originals with unlocked PDFs
                {!utility.canReplace ? <small>Available for PDFs selected in the desktop app.</small> : null}
              </span>
            </label>

            <div className="utilities-modal__warning">
              <AlertTriangle size={17} aria-hidden="true" />
              <span>Removing a password rewrites the PDF and may invalidate digital signatures.</span>
            </div>

            {utility.error ? <div className="utilities-modal__error" role="alert">{utility.error}</div> : null}
            {utility.result ? (
              <div className="utilities-modal__result" aria-live="polite">
                <p>
                  <strong>{utility.result.unlocked}</strong> unlocked - <strong>{utility.result.alreadyUnlocked}</strong> already unlocked - <strong>{utility.result.failed}</strong> failed
                </p>
                {failures.length ? (
                  <div className="utilities-modal__failures">
                    {failures.map((item) => (
                      <div className="utilities-modal__failure" key={item.selectionId}>
                        <AlertTriangle size={14} aria-hidden="true" />
                        <span title={item.displayName}>{item.displayName}</span>
                        <code>{item.errorCode}</code>
                        <small>{item.message}</small>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}

            <footer className="utilities-modal__actions">
              {utility.result?.openTarget ? (
                <>
                  <button
                    className="utilities-modal__secondary-button"
                    type="button"
                    onClick={() => void openActivity(utility.result!.activityId, utility.result!.openTarget === "file" ? "file" : "folder")}
                  >
                    {openLabel}
                  </button>
                  {utility.result.openTarget === "file" ? (
                    <button
                      className="utilities-modal__secondary-button"
                      type="button"
                      onClick={() => void openActivity(utility.result!.activityId, "folder")}
                    >
                      Open folder
                    </button>
                  ) : null}
                </>
              ) : null}
              <button
                className="utilities-modal__primary-button"
                type="button"
                disabled={utility.isProcessing || !utility.defaults}
                onClick={utility.requestPasswordRemoval}
              >
                {utility.isProcessing ? "Removing passwords..." : utility.selections.length > 1 ? "Remove passwords" : "Remove password"}
              </button>
            </footer>
          </div>
        )}
      </section>

      {utility.confirmSpaces ? (
        <div className="utilities-modal__confirm-backdrop" role="presentation">
          <section ref={confirmSpacesRef} className="utilities-modal__confirm glass-panel" role="alertdialog" aria-modal="true" aria-labelledby="pdf-password-spaces-title" tabIndex={-1}>
            <div className="glass-panel__shine" />
            <h3 id="pdf-password-spaces-title">Spaces are detected in the password</h3>
            <p>Choose whether to remove every space before trying the password.</p>
            <div className="utilities-modal__confirm-actions">
              <button className="utilities-modal__secondary-button" type="button" onClick={() => utility.resolvePasswordSpaces(true)}>
                Trim out spaces
              </button>
              <button className="utilities-modal__primary-button" type="button" onClick={() => utility.resolvePasswordSpaces(false)}>
                Continue as such
              </button>
            </div>
          </section>
        </div>
      ) : null}
    </div>
  );
}
