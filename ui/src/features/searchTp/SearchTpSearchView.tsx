import type { RefObject } from "react";
import { FileSelector } from "../../shared/components/FileSelector";
import { PortalExecutionOptions } from "../../shared/components/PortalExecutionOptions";
import { isTauri, pickNativeFile } from "../../lib/native";
import type { SearchTpReview } from "./api";
import type { SearchTpOptions } from "./types";

export function SearchTpSearchView({
  manualText, file, selectedPath, options, review, busy, error, inputRef,
  loginClientLabel = "",
  onManualTextChange, onFileChange, onSelectedPathChange, onOptionsChange, onRun,
  onChangeLoginClient, onFileError,
}: {
  manualText: string;
  file: File | null;
  selectedPath: string;
  options: SearchTpOptions;
  review: SearchTpReview | null;
  busy: boolean;
  error: string;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  loginClientLabel?: string;
  onManualTextChange: (value: string) => void;
  onFileChange: (file: File | null) => Promise<void>;
  onSelectedPathChange: (path: string) => Promise<void>;
  onFileError: (message: string) => void;
  onOptionsChange: (options: SearchTpOptions) => void;
  onChangeLoginClient?: () => void;
  onRun: () => void;
}) {
  const fileLabel = file?.name || selectedPath.split(/[\\/]/).pop() || "";

  return (
    <div className="search-tp-search">
      <label className="client-modal__field">
        <span>GSTINs</span>
        <textarea
          ref={inputRef}
          rows={6}
          value={manualText}
          placeholder="Paste GSTIN(s) separated by commas or new lines..."
          onChange={(event) => onManualTextChange(event.target.value)}
        />
      </label>
      <div className="search-tp-upload-row">
        <FileSelector
          ariaLabel="GSTIN workbook"
          accept=".xlsx,.xls,.csv"
          allowedExtensions={[".xlsx", ".xls", ".csv"]}
          files={fileLabel ? [{ id: fileLabel, label: fileLabel }] : []}
          placeholder="Paste/Drop GSTIN workbook here"
          browseLabel="Browse"
          onBrowse={async () => {
            if (!isTauri()) return false;
            const result = await pickNativeFile({
              title: "Choose GSTIN workbook",
              extensions: ["xlsx", "xls", "csv"],
              filterName: "GSTIN workbooks",
            });
            if (typeof result === "string") await onSelectedPathChange(result);
            return true;
          }}
          onUploadFiles={async (files) => onFileChange(files[0] ?? null)}
          onSelectExistingPath={async (path) => onSelectedPathChange(path)}
          onRemoveFile={() => { void onFileChange(null); }}
          onError={onFileError}
        />
        {review ? <span className="search-tp-inline-counts">{review.valid.length} valid, {review.duplicates.length} duplicate</span> : null}
      </div>
      <div className="search-tp-settings" aria-label="Search settings">
        <PortalExecutionOptions
          options={options}
          loginClientLabel={loginClientLabel}
          onChangeLoginClient={onChangeLoginClient}
          onChange={(changes) => onOptionsChange({ ...options, ...changes, ...(changes.showBrowser !== undefined && changes.keepBrowserOpen === undefined ? { keepBrowserOpen: changes.showBrowser } : {}) })}
        />
        <span className="search-tp-filing-status-control">
          <label>
            <input type="checkbox" checked={options.checkFilingStatus} onChange={(event) => onOptionsChange({ ...options, checkFilingStatus: event.target.checked })} />
            <span>Check filing status</span>
          </label>
          {options.checkFilingStatus ? (
            <span key="filing-arrow" className="search-tp-filing-arrow" aria-hidden="true">
              <svg width="100" height="90" viewBox="-40 0 100 90" fill="none">
                <path className="search-tp-filing-arrow__tail" d="M 0,15 C 40,15 40,48 -14,48" />
                <path className="search-tp-filing-arrow__head" d="M -2,37 L -14,48 L -5,59" />
              </svg>
            </span>
          ) : null}
        </span>
      </div>
      {!options.checkFilingStatus && error ? <div className="client-modal__error">{error}</div> : null}
      <div className="client-modal__actions search-tp-actions--split">
        {options.checkFilingStatus ? (
          <div className="search-tp-fy-limit-control">
            <span className="search-tp-fy-limit-wrap">
              <select
                className="search-tp-fy-limit"
                aria-label="Filing FY limit"
                value={options.filingFyLimit === null ? "all" : String(options.filingFyLimit)}
                onKeyDown={(event) => {
                  if (event.key === "ArrowUp" && options.filingFyLimit === 0) {
                    event.preventDefault();
                    onOptionsChange({ ...options, filingFyLimit: null });
                  }
                  if (event.key === "ArrowDown" && options.filingFyLimit === null) {
                    event.preventDefault();
                    onOptionsChange({ ...options, filingFyLimit: 0 });
                  }
                }}
                onChange={(event) => onOptionsChange({
                  ...options,
                  filingFyLimit: event.target.value === "all" ? null : Number(event.target.value),
                })}
              >
                <option value="0">Current FY only</option>
                <option value="1">Current + 1 FY</option>
                <option value="2">Current + 2 FYs</option>
                <option value="4">Current + 4 FYs</option>
                <option value="all">All available</option>
              </select>
              <svg
                className="search-tp-fy-limit-arrow"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <polyline points="6 9 12 15 18 9" />
              </svg>
            </span>
            {error ? <div className="client-modal__error">{error}</div> : null}
          </div>
        ) : <span />}
        <button className="pill-button" type="button" disabled={busy} onClick={onRun}>
          {busy ? "Checking..." : "Review and Run"}
        </button>
      </div>
    </div>
  );
}
