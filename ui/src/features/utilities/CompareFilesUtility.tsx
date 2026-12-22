import { Copy, Equal, XCircle } from "lucide-react";
import { FileSelector } from "../../shared/components/FileSelector";
import { COMPARE_ALGORITHMS, useCompareFilesUtility } from "./useCompareFilesUtility";
import type { CompareAlgorithm } from "./compareFilesApi";

type CompareFilesUtilityProps = {
  utility: ReturnType<typeof useCompareFilesUtility>;
};

function formatBytes(value: number): string {
  if (value < 1024 * 1024) return Math.round(value / 1024) + " KB";
  return (value / (1024 * 1024)).toFixed(1) + " MB";
}

export function CompareFilesUtility({ utility }: CompareFilesUtilityProps) {
  async function copyHash(value: string) {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      utility.setError("");
    } catch {
      utility.setError("Could not copy the hash to the clipboard.");
    }
  }

  const [file1, file2] = utility.selections;
  const hashReady = Boolean(utility.result);
  const comparisonHashes = utility.result?.hashes?.[utility.compareAlgorithm];
  const filesEqual = Boolean(comparisonHashes && comparisonHashes.file1 === comparisonHashes.file2);
  const displayedHashes = utility.result?.hashes?.[utility.displayAlgorithm];
  const status = utility.isProcessing
    ? "Calculating... " + (utility.job?.percent ?? 0) + "%"
    : utility.job?.status === "cancelled"
      ? "Comparison cancelled"
      : utility.result
        ? "Comparison complete"
        : "Awaiting inputs";

  return (
    <div className="utilities-modal__body compare-files-utility">
      <div className="compare-files-utility__intro">
        <p>Check if two files are EXACTLY the same using cryptographic hash values.</p>
      </div>

      {[file1, file2].map((selection, index) => (
        <label className="utilities-modal__field" key={index}>
          <span>File {index + 1}</span>
          <FileSelector
            ariaLabel={"File " + (index + 1)}
            accept="*/*"
            allowedExtensions={[]}
            files={selection ? [{ id: selection.kind === "path" ? selection.path : selection.file.name, label: selection.label }] : []}
            placeholder="Paste/Drop file here"
            disabled={utility.isProcessing}
            onBrowse={() => utility.browse(index as 0 | 1)}
            onUploadFiles={async (files) => {
              if (files[0]) utility.addUpload(index as 0 | 1, files[0]);
            }}
            onSelectExistingPath={async (path) => utility.addPath(index as 0 | 1, path)}
            onRemoveFile={() => utility.setSelection(index as 0 | 1, null)}
            onError={utility.setError}
          />
        </label>
      ))}

      <fieldset className="compare-files-utility__algorithms">
        <legend>Compare Using</legend>
        <div className="compare-files-utility__algorithm-grid">
          {COMPARE_ALGORITHMS.map((algorithm) => (
            <button
              key={algorithm.value}
              className="compare-files-utility__algorithm-button"
              type="button"
              aria-pressed={utility.compareAlgorithm === algorithm.value}
              disabled={utility.isProcessing}
              onClick={() => utility.setCompareAlgorithm(algorithm.value)}
            >
              {algorithm.label}
            </button>
          ))}
          <button
            className="utilities-modal__primary-button compare-files-utility__inline-compare"
            type="button"
            disabled={utility.isProcessing || !file1 || !file2}
            onClick={() => void utility.compare()}
          >
            {utility.isProcessing ? "Calculating..." : "Calculate and Compare"}
          </button>
        </div>
      </fieldset>
      {utility.isProcessing ? <div className="utilities-modal__actions compare-files-utility__compare-actions"><button className="utilities-modal__secondary-button" type="button" onClick={() => void utility.cancel()}>Cancel</button></div> : null}

      <div className="compare-files-utility__divider" />

      <label className="compare-files-utility__view-hash">
        <span>View Hash As:</span>
        <select
          className="utilities-modal__input"
          value={utility.displayAlgorithm}
          disabled={utility.isProcessing}
          onChange={(event) => utility.setDisplayAlgorithm(event.target.value as CompareAlgorithm)}
        >
          {COMPARE_ALGORITHMS.map((algorithm) => <option key={algorithm.value} value={algorithm.value}>{algorithm.label}</option>)}
        </select>
      </label>

      {[displayedHashes?.file1 ?? "", displayedHashes?.file2 ?? ""].map((hash, index) => (
        <div className="compare-files-utility__hash-row" key={index}>
          <span className="compare-files-utility__hash-label">File {index + 1} Hash</span>
          <div className="compare-files-utility__hash-control">
            <code>{hash || "—"}</code>
            <button
              className="utilities-modal__secondary-button"
              type="button"
              disabled={!hashReady || !hash}
              aria-label={"Copy File " + (index + 1) + " hash"}
              onClick={() => void copyHash(hash)}
            >
              <Copy size={15} aria-hidden="true" /> Copy
            </button>
          </div>
        </div>
      ))}

      {utility.job && utility.isProcessing ? (
        <div className="compare-files-utility__progress" aria-live="polite">
          <div><span>Reading files</span><span>{formatBytes(utility.job.bytes_processed)} / {formatBytes(utility.job.total_bytes)}</span></div>
          <progress max={100} value={utility.job.percent} />
        </div>
      ) : null}

      {utility.error ? <div className="utilities-modal__error" role="alert">{utility.error}</div> : null}

      <div className={"compare-files-utility__status compare-files-utility__status--" + (utility.result ? (filesEqual ? "equal" : "different") : "neutral")} aria-live="polite">
        <span>Status: {status}</span>
        {utility.result ? (
          filesEqual ? (
            <span className="compare-files-utility__status-detail"><Equal size={17} aria-hidden="true" /> Files are equal{utility.result.same_file ? " (same file selected twice)" : ""}</span>
          ) : (
            <span className="compare-files-utility__status-detail"><XCircle size={17} aria-hidden="true" /> Files are different</span>
          )
        ) : null}
      </div>
    </div>
  );
}
