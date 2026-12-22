import { AlertCircle, Download, FolderOpen, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, requestJson } from "../../api/client";
import { useRecentManualDownloads, type RecentManualDownload } from "./useRecentManualDownloads";

const MAX_VISIBLE_TOASTS = 4;
const AUTO_DISMISS_MS = 4000;

function formatFileSize(size: number | null): string {
  if (typeof size !== "number" || !Number.isFinite(size) || size <= 0) return "";
  if (size < 1024) return `${size} B`;
  const kb = size / 1024;
  if (kb < 1024) return `${kb.toFixed(kb >= 10 ? 0 : 1)} KB`;
  const mb = kb / 1024;
  return `${mb.toFixed(mb >= 10 ? 0 : 1)} MB`;
}

function savedLocation(targetPath: string): string {
  const normalized = targetPath.trim().replace(/[\\/]+$/, "");
  const lastSeparator = Math.max(normalized.lastIndexOf("\\"), normalized.lastIndexOf("/"));
  return lastSeparator > 0 ? normalized.slice(0, lastSeparator) : normalized;
}

type ToastProps = {
  entry: RecentManualDownload;
  onDismiss: (id: number) => void;
};

function ManualDownloadToast({ entry, onDismiss }: ToastProps) {
  const timerRef = useRef<ReturnType<typeof window.setTimeout> | null>(null);
  const [openError, setOpenError] = useState("");

  const startTimer = useCallback(() => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => onDismiss(entry.id), AUTO_DISMISS_MS);
  }, [entry.id, onDismiss]);

  useEffect(() => {
    startTimer();
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, [startTimer]);

  const isFailure = entry.status === "failed";
  const sizeText = formatFileSize(entry.size);
  const location = savedLocation(entry.targetPath);
  const savedMeta = [`Saved to ${location || "Downloads"}`, sizeText].filter(Boolean).join(" · ");
  const message = isFailure ? entry.error || "Save failed" : openError || savedMeta;

  const openFile = () => {
    void requestJson("/api/manual-download/open", {
      method: "POST",
      body: JSON.stringify({ target_path: entry.targetPath }),
    }).catch((error: unknown) => {
      if (error instanceof DOMException && error.name === "AbortError") return;
      setOpenError(error instanceof ApiError ? error.message : "Could not open the download.");
      startTimer();
    });
  };

  const revealFolder = () => {
    void requestJson("/api/manual-download/reveal-in-folder", {
      method: "POST",
      body: JSON.stringify({ target_path: entry.targetPath }),
    }).catch(() => {});
  };

  const pauseTimer = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };

  return (
    <div
      className={`manual-download-toast${isFailure ? " manual-download-toast--failed" : ""}`}
      role="status"
      aria-live="polite"
      onMouseEnter={pauseTimer}
      onMouseLeave={startTimer}
    >
      <span className="manual-download-toast__icon" aria-hidden="true">
        {isFailure ? <AlertCircle size={18} strokeWidth={2.25} /> : <Download size={18} strokeWidth={2.25} />}
      </span>
      <div className="manual-download-toast__body">
        <p className="manual-download-toast__filename" title={entry.filename}>
          {entry.filename}
        </p>
        <p className="manual-download-toast__meta" title={message}>
          {message}
        </p>
      </div>
      {!isFailure ? (
        <>
          {entry.canOpen && !openError ? <button
            type="button"
            className="manual-download-toast__btn"
            onClick={openFile}
            title="Open file"
            aria-label="Open file"
          >
            Open
          </button> : null}
          <button
            type="button"
            className="manual-download-toast__icon-btn"
            onClick={revealFolder}
            title="Show in folder"
            aria-label="Show in folder"
          >
            <FolderOpen size={18} strokeWidth={2.25} />
          </button>
        </>
      ) : null}
      <button
        type="button"
        className="manual-download-toast__icon-btn manual-download-toast__close"
        onClick={() => onDismiss(entry.id)}
        title="Dismiss"
        aria-label="Dismiss"
      >
        <X size={16} strokeWidth={2.5} />
      </button>
    </div>
  );
}

export function ManualDownloadToastStack() {
  const { items, dismiss } = useRecentManualDownloads();

  const visible = useMemo(() => items.slice(-MAX_VISIBLE_TOASTS), [items]);
  if (visible.length === 0) return null;

  return (
    <div className="manual-download-toast-stack" aria-label="Recent downloads">
      {visible.map((entry) => (
        <ManualDownloadToast key={entry.id} entry={entry} onDismiss={dismiss} />
      ))}
    </div>
  );
}
