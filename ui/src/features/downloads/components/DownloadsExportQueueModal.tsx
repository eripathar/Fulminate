import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";

type QueueResultItem = {
  key: string;
  label: string;
  status: "done" | "error" | "cancelled" | "stopped";
  message: string;
  outputPath?: string;
  validationMessage?: string;
  errors: string[];
};

type DownloadsExportQueueModalProps = {
  isBusy: boolean;
  isOpen: boolean;
  currentLabel: string;
  currentMessage: string;
  completedJobs: number;
  totalJobs: number;
  stoppedEarly: boolean;
  results: QueueResultItem[];
  onOpenFolder: (outputPath: string) => void;
  onClose: () => void;
};

type ParsedFailure = {
  summary: string;
  detail: string;
};

type FailureGroup = {
  summary: string;
  detail: string;
  items: string[];
};

function folderPathFromOutput(outputPath?: string): string {
  if (!outputPath) {
    return "";
  }
  const parts = outputPath.split(/[/\\]+/);
  parts.pop();
  return parts.join("\\");
}

function toSentenceCase(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) {
    return "";
  }
  return trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
}

function cleanFailureNoise(value: string): string {
  return value
    .replace(/\s*=+\s*logs\s*=+\s*waiting for event\s+"download"\s*=+/gi, "")
    .replace(/\s*=+\s*waiting for event\s+"download"\s*=+/gi, "")
    .replace(/\s*logs\s*=+\s*waiting for event\s+"download"/gi, "")
    .replace(/\s*=+\s*/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function parseFailure(rawError: string): ParsedFailure {
  const cleaned = cleanFailureNoise(rawError);
  if (!cleaned) {
    return {
      summary: "Download failed.",
      detail: "",
    };
  }

  const lower = cleaned.toLowerCase();
  if (lower.includes("could not navigate to electronic cash ledger page")) {
    return {
      summary: "Could not open the Electronic Cash Ledger page.",
      detail: "The portal navigation did not reach the ledger page before the download step started.",
    };
  }

  const timeoutMatch = cleaned.match(/Timeout\s+\d+ms\s+exceeded while waiting for event\s+"download"/i);
  if (timeoutMatch) {
    return {
      summary: "The file download did not start before the timeout.",
      detail: "The portal did not trigger a browser download within the expected time window.",
    };
  }

  const downloadFailedMatch = cleaned.match(/download failed:\s*(.+)$/i);
  if (downloadFailedMatch) {
    return {
      summary: toSentenceCase(downloadFailedMatch[1].trim().replace(/[.]+$/g, "")) + ".",
      detail: "",
    };
  }

  return {
    summary: toSentenceCase(cleaned.replace(/[.]+$/g, "")) + ".",
    detail: "",
  };
}

function buildFailureGroups(results: QueueResultItem[]): FailureGroup[] {
  const grouped = new Map<string, FailureGroup>();
  for (const result of results) {
    const rawError = result.errors[0] || result.message || "Download failed.";
    const parsed = parseFailure(rawError);
    const key = `${parsed.summary}|||${parsed.detail}`;
    const existing = grouped.get(key);
    if (existing) {
      existing.items.push(result.label);
      continue;
    }
    grouped.set(key, {
      summary: parsed.summary,
      detail: parsed.detail,
      items: [result.label],
    });
  }
  return Array.from(grouped.values()).sort((left, right) => right.items.length - left.items.length);
}

export function DownloadsExportQueueModal({
  isBusy,
  isOpen,
  currentLabel,
  currentMessage,
  completedJobs,
  totalJobs,
  stoppedEarly,
  results,
  onOpenFolder,
  onClose,
}: DownloadsExportQueueModalProps) {
  const modalRef = useModalAccessibility<HTMLDivElement>({
    onClose: () => {
      if (!isBusy) onClose();
    },
    closeOnEscape: !isBusy,
    enabled: isOpen,
  });

  if (!isOpen) {
    return null;
  }

  const title = isBusy ? "Running Export" : "Export Result";
  const successfulResults = results.filter((result) => result.status === "done");
  const failedResults = results.filter((result) => result.status === "error");
  const failureGroups = buildFailureGroups(failedResults);
  const consoFolder = successfulResults.find((result) => /conso/i.test(result.label))?.outputPath;
  const ledgerFolder = successfulResults.find((result) => /ecl|ecrl|ecrr/i.test(result.label))?.outputPath;

  return (
    <div className="client-modal-backdrop" role="presentation">
      <div
        ref={modalRef}
        className="client-modal glass-panel overview-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="downloads-export-queue-title"
        tabIndex={-1}
      >
        <div className="glass-panel__shine" />
        <div className="overview-modal__header">
          <h2 id="downloads-export-queue-title">{title}</h2>
          {!isBusy ? (
            <button className="icon-button" type="button" aria-label="Close" onClick={onClose}>
              <span aria-hidden="true">×</span>
            </button>
          ) : null}
        </div>

        <p className="overview-modal__copy">{currentMessage || "Starting export..."}</p>
        <div className="overview-modal__stack">
          <div className="overview-modal__section">
            <h3>Progress</h3>
            <p>{completedJobs}/{totalJobs} job(s) completed</p>
            {currentLabel ? <p>{currentLabel}</p> : null}
            {stoppedEarly ? <p>The queue was stopped before all selected jobs finished.</p> : null}
          </div>

          {!isBusy && (consoFolder || ledgerFolder) ? (
            <div className="overview-modal__section">
              <h3>Folders</h3>
              {consoFolder ? <p className="u-mono-code u-allow-select">Conso: {folderPathFromOutput(consoFolder)}</p> : null}
              {ledgerFolder ? <p className="u-mono-code u-allow-select">Ledgers: {folderPathFromOutput(ledgerFolder)}</p> : null}
            </div>
          ) : null}

          {!isBusy && successfulResults.some((result) => Boolean(result.outputPath)) ? (
            <div className="overview-modal__section">
              <h3>Open Folder</h3>
              {successfulResults.filter((result) => Boolean(result.outputPath)).map((result) => (
                <div key={`${result.key}-open`} className="overview-modal__log-line">
                  <button className="ghost-button" type="button" onClick={() => onOpenFolder(result.outputPath ?? "")}>
                    {result.label}
                  </button>
                </div>
              ))}
            </div>
          ) : null}

          {!isBusy && failedResults.length > 0 ? (
            <div className="overview-modal__section downloads-queue-failures">
              <h3>Failed</h3>
              {failureGroups.map((group, index) => (
                <article key={`${group.summary}-${index}`} className="downloads-queue-failure-card">
                  <div className="downloads-queue-failure-card__header">
                    <strong>{group.summary}</strong>
                    <span>{group.items.length} item{group.items.length === 1 ? "" : "s"}</span>
                  </div>
                  {group.detail ? <p className="downloads-queue-failure-card__detail">{group.detail}</p> : null}
                  <p className="downloads-queue-failure-card__items">{group.items.join(", ")}</p>
                </article>
              ))}
            </div>
          ) : null}
        </div>

        {!isBusy ? (
          <div className="overview-modal__actions">
            <button className="pill-button" type="button" onClick={onClose}>
              Close
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
