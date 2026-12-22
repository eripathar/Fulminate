import { useAppStatus } from "../../app/status/AppStatusContext";
import { X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import {
  cancelSearchTpJob,
  getSearchTpJob,
  reviewSearchTpInput,
  reviewSearchTpPath,
  preloadSearchTpCaptcha,
  startSearchTpJob,
  type SearchTpJob,
  type SearchTpRecoveryAudit,
  type SearchTpReview,
} from "./api";
import { SearchTpJobView } from "./SearchTpJobView";
import { SearchTpReviewPanel } from "./SearchTpReviewPanel";
import { SearchTpSearchView } from "./SearchTpSearchView";
import type { SearchTpOptions } from "./types";
import type { ClientRecord } from "../clients/records";

const DEFAULT_OPTIONS: SearchTpOptions = {
  withLogin: false,
  showBrowser: true,
  keepBrowserOpen: true,
  saveScreenshots: false,
  checkFilingStatus: false,
  filingFyLimit: 0,
};

export function SearchTpModal({
  onClose,
  sessionId = "",
  loginClient = null,
  onRequireLogin,
  onChangeLoginClient,
  onEnsureLogin,
  onLoginClientCleared,
}: {
  onClose: () => void;
  sessionId?: string;
  loginClient?: ClientRecord | null;
  onRequireLogin?: () => void;
  onChangeLoginClient?: () => void;
  onEnsureLogin?: (client: ClientRecord) => Promise<string>;
  onLoginClientCleared?: () => void;
}) {
  const [manualText, setManualText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [selectedPath, setSelectedPath] = useState("");
  const [review, setReview] = useState<SearchTpReview | null>(null);
  const [job, setJob] = useState<SearchTpJob | null>(null);
  const [options, setOptions] = useState<SearchTpOptions>(DEFAULT_OPTIONS);
  const [pendingWithLogin, setPendingWithLogin] = useState(false);
  const { pushNotification } = useAppStatus();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const pollBusyRef = useRef(false);

  const isRunning = job?.status === "running";
  const pendingCount = isRunning ? Math.max(0, job.total - job.completed) : 0;

  const requestClose = useCallback(async () => {
    if (isRunning && job) {
      const label = pendingCount === 1 ? "GSTIN is" : "GSTINs are";
      if (!window.confirm(`${pendingCount} pending ${label} still being searched.\n\nStop the run and close Search TP?`)) return;
      await cancelSearchTpJob(job.jobId).catch(() => undefined);
    }
    onClose();
  }, [isRunning, job, onClose, pendingCount]);

  const modalRef = useModalAccessibility<HTMLElement>({ onClose: requestClose, closeOnEscape: false });

  useEffect(() => {
    inputRef.current?.focus();
    void preloadSearchTpCaptcha().catch(() => {
      // The actual workflow retains its existing manual CAPTCHA fallback.
    });
  }, []);

  useEffect(() => {
    if (!pendingWithLogin || (!sessionId && !loginClient)) {
      return;
    }
    setPendingWithLogin(false);
    setOptions((current) => ({ ...current, withLogin: true }));
    setError("");
  }, [loginClient, pendingWithLogin, sessionId]);

  useEffect(() => {
    if (!loginClient || options.withLogin || job) {
      return;
    }
    setOptions((current) => ({ ...current, withLogin: true }));
    setError("");
  }, [job, loginClient, options.withLogin]);

  useEffect(() => {
    if (!options.withLogin || sessionId || loginClient) {
      return;
    }
    setOptions((current) => ({ ...current, withLogin: false }));
    setError("GST login is no longer detected. Click With Login again to choose a client.");
  }, [loginClient, options.withLogin, sessionId]);

  useEffect(() => {
    if (!job || job.status !== "running") return undefined;
    const handle = window.setInterval(() => {
      if (pollBusyRef.current) return;
      pollBusyRef.current = true;
      void getSearchTpJob(job.jobId)
        .then((nextJob) => setJob((current) => current?.jobId === nextJob.jobId ? nextJob : current))
        .catch((nextError) => setError(nextError instanceof Error ? nextError.message : "Could not refresh Search TP progress."))
        .finally(() => { pollBusyRef.current = false; });
    }, 800);
    return () => window.clearInterval(handle);
  }, [job?.jobId, job?.status]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      void requestClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  });

  async function runReview() {
    setBusy(true);
    setError("");
    try {
      const nextReview = selectedPath
        ? await reviewSearchTpPath(manualText, selectedPath)
        : await reviewSearchTpInput(manualText, file);
      setReview(nextReview);
      if (!nextReview.valid.length && !nextReview.suggestions.length && !nextReview.invalid.length) {
        setError("No GSTIN inputs found.");
        return;
      }
      if (!nextReview.invalid.length && !nextReview.suggestions.length) await runJob(nextReview.valid, []);
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : "Search TP review failed.");
    } finally {
      setBusy(false);
    }
  }

  async function runJob(gstins: string[], audits: SearchTpRecoveryAudit[]) {
    setBusy(true);
    setError("");
    try {
      let runSessionId = sessionId;
      if (options.withLogin && !runSessionId) {
        if (!loginClient || !onEnsureLogin) {
          setError("Choose a client for With Login before continuing.");
          return;
        }
        runSessionId = await onEnsureLogin(loginClient);
      }
      setJob(await startSearchTpJob(gstins, { ...options, sessionId: runSessionId }, audits));
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : "Search TP failed to start.");
    } finally {
      setBusy(false);
    }
  }

  function handleOptionsChange(nextOptions: SearchTpOptions) {
    if (nextOptions.withLogin && !sessionId && !loginClient) {
      setPendingWithLogin(true);
      setError("");
      onRequireLogin?.();
      setOptions({ ...nextOptions, withLogin: false });
      return;
    }
    if (!nextOptions.withLogin) {
      setPendingWithLogin(false);
      onLoginClientCleared?.();
    }
    setOptions(nextOptions);
  }

  return (
    <div className="client-modal-backdrop">
      <section ref={modalRef} className="client-modal glass-panel search-tp-modal" role="dialog" aria-modal="true" aria-label="Search Taxpayer" tabIndex={-1}>
        <div className="glass-panel__shine" />
        <div className="client-modal__header">
          <h2>Search Taxpayer</h2>
          <button className="icon-button search-tp-close-button" type="button" aria-label="Close Search Taxpayer" onClick={() => void requestClose()}><X size={18} /></button>
        </div>

        <div className="search-tp-view" key={job ? "job" : review ? "review" : "search"}>
          {!job && review && (review.invalid.length > 0 || review.suggestions.length > 0) ? (
            <SearchTpReviewPanel
              review={review}
              showBrowser={options.showBrowser}
              busy={busy}
              onBack={() => setReview(null)}
              onContinue={(gstins, audits) => void runJob(gstins, audits)}
            />
          ) : !job ? (
            <SearchTpSearchView
              manualText={manualText}
              file={file}
              selectedPath={selectedPath}
              options={options}
              review={review}
              busy={busy}
              error={error}
              inputRef={inputRef}
              loginClientLabel={loginClient ? loginClient.name || loginClient.displayName || loginClient.username : ""}
              onManualTextChange={(value) => { setManualText(value); setReview(null); }}
              onFileChange={async (value) => {
                if (value) await reviewSearchTpInput("", value);
                setFile(value); setSelectedPath(""); setReview(null); setError("");
              }}
              onSelectedPathChange={async (value) => {
                if (value) await reviewSearchTpPath("", value);
                setSelectedPath(value); setFile(null); setReview(null); setError("");
              }}
              onFileError={(message) => { setError(message); if (message) pushNotification(message, { severity: "error" }); }}
              onOptionsChange={handleOptionsChange}
              onChangeLoginClient={onChangeLoginClient}
              onRun={() => void runReview()}
            />
          ) : <SearchTpJobView job={job} error={error} onClose={() => void requestClose()} />}
        </div>
      </section>
    </div>
  );
}
