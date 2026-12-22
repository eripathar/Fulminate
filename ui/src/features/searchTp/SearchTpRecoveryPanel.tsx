import { Search, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  recoverSearchTpByPan,
  recoverSearchTpLocally,
  type SearchTpInvalidGstin,
  type SearchTpLocalRecovery,
  type SearchTpPanMatch,
  type SearchTpRecoveryCandidate,
} from "./api";
import type { AcceptedRecovery } from "./types";

function changedPositions(original: string, recovered: string): string {
  const positions: number[] = [];
  for (let index = 0; index < Math.max(original.length, recovered.length); index += 1) {
    if (original[index] !== recovered[index]) positions.push(index + 1);
  }
  return positions.join(", ");
}

function confidenceLabel(candidate: SearchTpRecoveryCandidate): string {
  if (candidate.changes.length === 1 && candidate.changes[0] === 14) return "Checksum correction";
  if (candidate.changes.length === 1) return "Strong match";
  return "Possible match";
}

function HighlightedGstin({ original, recovered }: { original: string; recovered: string }) {
  return (
    <strong>
      {Array.from(recovered).map((char, index) => (
        <span key={`${char}-${index}`} className={original[index] !== char ? "search-tp-candidate__changed" : undefined}>{char}</span>
      ))}
    </strong>
  );
}

export function SearchTpRecoveryPanel({
  item,
  showBrowser,
  onAccept,
}: {
  item: SearchTpInvalidGstin;
  showBrowser: boolean;
  onAccept: (entries: AcceptedRecovery[]) => void;
}) {
  const original = item.gstin || item.raw;
  const missingCount: 1 | 2 = original.length === 13 ? 2 : 1;
  const [positions, setPositions] = useState<number[]>([]);
  const [recovery, setRecovery] = useState<SearchTpLocalRecovery | null>(null);
  const [panMatches, setPanMatches] = useState<SearchTpPanMatch[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [showWider, setShowWider] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function resolveLocal(wildcardCount: 1 | 2, unrestricted: boolean, selectedPositions: number[] = []) {
    setBusy(true);
    setError("");
    try {
      const result = await recoverSearchTpLocally(original, selectedPositions, wildcardCount, unrestricted);
      setRecovery(result);
      setSelected(result.candidates.length ? [result.candidates[0].gstin] : []);
      setPanMatches([]);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : "GSTIN recovery failed.");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void resolveLocal(missingCount, false);
    // The original input is stable while this panel is mounted.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [original]);

  const pan = useMemo(() => recovery?.pan || "", [recovery]);

  async function lookupPan() {
    if (!pan) return;
    setBusy(true);
    setError("");
    try {
      const matches = await recoverSearchTpByPan(pan, showBrowser);
      setPanMatches(matches);
      setSelected(matches.filter((match) => match.stateCode === original.slice(0, 2)).map((match) => match.gstin));
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : "PAN lookup failed.");
    } finally {
      setBusy(false);
    }
  }

  function acceptSelection() {
    const candidateMap = new Map((recovery?.candidates ?? []).map((candidate) => [candidate.gstin, candidate]));
    const panMap = new Map(panMatches.map((match) => [match.gstin, match]));
    onAccept(selected.map((gstin) => {
      const candidate = candidateMap.get(gstin);
      const panMatch = panMap.get(gstin);
      return {
        gstin,
        audit: {
          originalInput: original,
          recoveredGstin: gstin,
          method: panMatch ? "PAN lookup" : candidate?.changes.length === 2 ? "Two-character recovery" : "Local GSTIN recovery",
          pattern: recovery?.pattern ?? "",
          changedPositions: candidate ? candidate.changes.map((position) => position + 1).join(", ") : changedPositions(original, gstin),
          panUsed: panMatch ? pan : "",
          portalStatus: panMatch?.status ?? "",
          accepted: true,
          error: "",
        },
      };
    }));
  }

  const displayedCandidates = panMatches.length ? panMatches : recovery?.candidates ?? [];

  return (
    <div className="search-tp-recovery">
      <div className="search-tp-recovery__summary">
        <span>Entered GSTIN</span>
        <strong>{original}</strong>
        <span>Problem found</span>
        <strong>{item.message}</strong>
      </div>

      <div className="search-tp-recovery__section-head">
        <strong>{panMatches.length ? "GST registrations found for PAN" : "Likely corrections"}</strong>
        {!busy && !displayedCandidates.length ? <span>No strong correction found</span> : null}
      </div>

      {busy ? <div className="search-tp-recovery__loading">Checking valid possibilities...</div> : null}
      {error ? <div className="client-modal__error">{error}</div> : null}
      {recovery?.truncated ? <p className="search-tp-review__note">Showing the 20 closest valid possibilities.</p> : null}

      <div className="search-tp-candidate-list">
        {displayedCandidates.map((candidate) => {
          const panCandidate = "stateName" in candidate;
          const gstin = candidate.gstin;
          return (
            <label key={gstin} className="search-tp-candidate">
              <input
                type="checkbox"
                checked={selected.includes(gstin)}
                onChange={() => setSelected((current) => current.includes(gstin)
                  ? current.filter((value) => value !== gstin)
                  : [...current, gstin])}
              />
              <span className="search-tp-candidate__main">
                {panCandidate ? <strong>{gstin}</strong> : <HighlightedGstin original={original} recovered={gstin} />}
                {(() => {
                  const candidateSubtext = panCandidate ? [candidate.tradeName || candidate.legalName, candidate.stateName].filter(Boolean).join(" | ") : candidate.reason;
                  return <small title={candidateSubtext}>{candidateSubtext}</small>;
                })()}
              </span>
              {panCandidate
                ? <span className={`search-tp-status search-tp-status--${candidate.status.toLowerCase()}`}>{candidate.status || "Unknown"}</span>
                : <span className="search-tp-confidence">{confidenceLabel(candidate)}</span>}
            </label>
          );
        })}
      </div>

      {showWider && original.length === 15 ? (
        <div className="search-tp-wider">
          <span>Select suspected characters, or leave all unselected to check every position.</span>
          <div className="search-tp-position-grid" aria-label="Suspected GSTIN positions">
            {Array.from(original).map((char, index) => (
              <button
                key={`${char}-${index}`}
                type="button"
                className={positions.includes(index) ? "is-active" : ""}
                disabled={index >= 13 || busy}
                title={index === 13 ? "Character 14 is always Z" : index === 14 ? "Character 15 is the checksum" : `Character ${index + 1}`}
                onClick={() => setPositions((current) => current.includes(index) ? current.filter((value) => value !== index) : [...current, index].slice(-2))}
              >
                <span>{char}</span><small>{index + 1}</small>
              </button>
            ))}
          </div>
          <button className="ghost-button" type="button" disabled={busy || positions.length === 1} onClick={() => void resolveLocal(2, true, positions)}>
            Check two-character possibilities
          </button>
        </div>
      ) : null}

      <div className="search-tp-recovery__controls">
        {original.length === 15 ? (
          <button className="ghost-button" type="button" disabled={busy} onClick={() => setShowWider((current) => !current)}>
            <SlidersHorizontal size={15} /> {showWider ? "Hide wider search" : "Search wider"}
          </button>
        ) : null}
        {pan ? <button className="ghost-button" type="button" disabled={busy} onClick={() => void lookupPan()}><Search size={15} /> Search using PAN</button> : null}
      </div>

      <div className="client-modal__actions search-tp-actions--right">
        <button className="pill-button" type="button" disabled={!selected.length || busy} onClick={acceptSelection}>
          <ShieldCheck size={15} /> Use Selected
        </button>
      </div>
    </div>
  );
}
