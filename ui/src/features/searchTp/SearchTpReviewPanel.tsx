import { ChevronDown, ChevronUp, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import type { SearchTpCorrectionSuggestion, SearchTpRecoveryAudit, SearchTpReview } from "./api";
import { SearchTpRecoveryPanel } from "./SearchTpRecoveryPanel";
import type { AcceptedRecovery } from "./types";

function CorrectedGstin({ suggestion }: { suggestion: SearchTpCorrectionSuggestion }) {
  const changed = new Set(suggestion.changes);
  return (
    <span className="u-mono-code search-tp-correction__corrected">
      {Array.from(suggestion.corrected).map((char, index) => <span key={`${char}-${index}`} className={changed.has(index) ? "search-tp-correction__changed" : undefined}>{char}</span>)}
    </span>
  );
}

export function SearchTpReviewPanel({
  review,
  showBrowser,
  busy,
  onBack,
  onContinue,
}: {
  review: SearchTpReview;
  showBrowser: boolean;
  busy: boolean;
  onBack: () => void;
  onContinue: (gstins: string[], audits: SearchTpRecoveryAudit[]) => void;
}) {
  const [acceptedCorrections, setAcceptedCorrections] = useState<string[]>([]);
  const [recoveries, setRecoveries] = useState<Record<string, AcceptedRecovery>>({});
  const [expanded, setExpanded] = useState("");
  const recovered = Object.values(recoveries);
  const runGstins = useMemo(
    () => Array.from(new Set([...review.valid, ...acceptedCorrections, ...recovered.map((item) => item.gstin)])),
    [acceptedCorrections, recovered, review.valid],
  );
  const correctedDuplicateCount = review.valid.length + acceptedCorrections.length + recovered.length - runGstins.length;

  function continueRun() {
    const audits: SearchTpRecoveryAudit[] = [
      ...review.suggestions.map((suggestion) => ({
        originalInput: suggestion.original,
        recoveredGstin: acceptedCorrections.includes(suggestion.corrected) ? suggestion.corrected : "",
        method: "OCR correction",
        pattern: "",
        changedPositions: suggestion.changes.map((position) => position + 1).join(", "),
        panUsed: "",
        portalStatus: "",
        accepted: acceptedCorrections.includes(suggestion.corrected),
        error: acceptedCorrections.includes(suggestion.corrected) ? "" : "OCR correction not accepted",
      })),
      ...review.invalid.filter((item) => !recovered.some((entry) => entry.audit.originalInput === (item.gstin || item.raw))).map((item) => ({
        originalInput: item.gstin || item.raw,
        recoveredGstin: "",
        method: "Recovery",
        pattern: "",
        changedPositions: "",
        panUsed: "",
        portalStatus: "",
        accepted: false,
        error: "Recovery not completed or skipped",
      })),
      ...recovered.map((item) => item.audit),
    ];
    onContinue(runGstins, audits);
  }

  return (
    <div className="search-tp-review">
      <h3>Review GSTINs</h3>
      <div className="search-tp-review__counts">
        <span>Valid GSTINs: {review.valid.length}</span>
        <span>Recovered: {recovered.length + acceptedCorrections.length}</span>
        <span>Duplicates skipped: {review.duplicates.length + correctedDuplicateCount}</span>
        <span>Invalid pending: {review.invalid.length - new Set(recovered.map((item) => item.audit.originalInput)).size}</span>
      </div>

      {review.suggestions.map((suggestion) => (
        <label key={`${suggestion.raw}-${suggestion.corrected}`} className="search-tp-correction">
          <input type="checkbox" checked={acceptedCorrections.includes(suggestion.corrected)} onChange={() => setAcceptedCorrections((current) => current.includes(suggestion.corrected) ? current.filter((item) => item !== suggestion.corrected) : [...current, suggestion.corrected])} />
          <span className="search-tp-correction__content">
            <span className="search-tp-correction__label">Accept OCR correction</span>
            <span className="u-mono-code">{suggestion.original}</span><span aria-hidden="true">-&gt;</span><CorrectedGstin suggestion={suggestion} />
          </span>
        </label>
      ))}

      <div className="search-tp-invalid-list">
        {review.invalid.map((item, index) => {
          const key = `${item.gstin || item.raw}-${index}`;
          const isExpanded = expanded === key;
          const recoveredForInput = recovered.filter((entry) => entry.audit.originalInput === (item.gstin || item.raw));
          return (
            <div key={key} className={`search-tp-invalid${isExpanded ? " is-expanded" : ""}`}>
              <button className="search-tp-invalid__summary" type="button" onClick={() => setExpanded(isExpanded ? "" : key)}>
                <span><strong>{item.gstin || item.raw}</strong><small>{recoveredForInput.length ? `${recoveredForInput.length} recovered` : item.message}</small></span>
                {isExpanded ? <ChevronUp size={17} /> : <ChevronDown size={17} />}
              </button>
              {isExpanded ? (
                <SearchTpRecoveryPanel
                  item={item}
                  showBrowser={showBrowser}
                  onAccept={(entries) => {
                    setRecoveries((current) => {
                      const next = { ...current };
                      for (const entry of entries) next[entry.gstin] = entry;
                      return next;
                    });
                    setExpanded("");
                  }}
                />
              ) : null}
            </div>
          );
        })}
      </div>

      {recovered.length ? (
        <div className="search-tp-recovered-strip">
          {recovered.map((entry) => <span key={entry.gstin}>{entry.gstin}<button type="button" aria-label={`Remove ${entry.gstin}`} onClick={() => setRecoveries((current) => { const next = { ...current }; delete next[entry.gstin]; return next; })}>x</button></span>)}
        </div>
      ) : null}

      <div className="client-modal__actions search-tp-actions--right">
        <button className="ghost-button" type="button" onClick={onBack} disabled={busy}><RotateCcw size={15} /> Back</button>
        <button className="pill-button" type="button" onClick={continueRun} disabled={busy || !runGstins.length}>Continue with {runGstins.length} GSTIN{runGstins.length === 1 ? "" : "s"}</button>
      </div>
    </div>
  );
}
