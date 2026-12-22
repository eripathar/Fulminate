import { applicationSessionHeaders } from "../../api/appSession";
import { Download } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { requestJson, sidecarAuthHeaders, waitForRuntimeBaseUrl } from "../../api/client";
import { focusAppWindow, isTauri, pickSaveFilePath } from "../../lib/native";
import type { PendingManualDownload } from "./useManualDownloadPending";

type Props = {
  pending: PendingManualDownload | null;
  onResolved: () => Promise<void> | void;
  onError?: (message: string) => void;
};

function formatFileSize(size: number | null): string {
  if (typeof size !== "number" || !Number.isFinite(size) || size <= 0) {
    return "Unknown size";
  }
  if (size < 1024) return `${size} B`;
  const kb = size / 1024;
  if (kb < 1024) return `${kb.toFixed(kb >= 10 ? 0 : 1)} KB`;
  const mb = kb / 1024;
  return `${mb.toFixed(mb >= 10 ? 0 : 1)} MB`;
}

export function ManualDownloadBanner({ pending, onResolved, onError }: Props) {
  const [isSaving, setIsSaving] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const focusedKeyRef = useRef("");

  useEffect(() => {
    if (!pending) {
      focusedKeyRef.current = "";
      return;
    }
    const key = `${pending.capturedAt}:${pending.filename}`;
    if (focusedKeyRef.current === key) return;
    focusedKeyRef.current = key;
    let cleanup: (() => void) | undefined;
    let cancelled = false;
    void focusAppWindow("Save as").then((restoreTitle) => {
      if (cancelled) {
        restoreTitle();
        return;
      }
      cleanup = restoreTitle;
    });
    return () => {
      cancelled = true;
      cleanup?.();
    };
  }, [pending]);

  if (!pending) return null;

  const filename = pending.filename || "download";

  const dismiss = async () => {
    try {
      await requestJson("/api/manual-download/dismiss", { method: "POST" });
    } catch {
      // Backend may already have cleared it.
    }
    await onResolved();
  };

  const saveAs = async () => {
    setErrorMessage("");
    setIsSaving(true);
    try {
      if (isTauri()) {
        const targetPath = await pickSaveFilePath(filename, "Save as");
        if (!targetPath) return;
        await requestJson("/api/manual-download/save", {
          method: "POST",
          body: JSON.stringify({ target_path: targetPath }),
        });
        await onResolved();
        return;
      }

      const baseUrl = await waitForRuntimeBaseUrl();
      const response = await fetch(`${baseUrl}/api/manual-download/file`, {
        headers: { ...sidecarAuthHeaders(), ...applicationSessionHeaders() },
      });
      if (!response.ok) {
        throw new Error(`Download failed: ${response.status} ${response.statusText}`);
      }
      const blob = await response.blob();

      const showSaveFilePicker = (window as unknown as {
        showSaveFilePicker?: (options?: {
          suggestedName?: string;
        }) => Promise<FileSystemFileHandle>;
      }).showSaveFilePicker;

      if (typeof showSaveFilePicker === "function") {
        let handle: FileSystemFileHandle;
        try {
          handle = await showSaveFilePicker({ suggestedName: filename });
        } catch (pickerError) {
          if ((pickerError as DOMException)?.name === "AbortError") return;
          throw pickerError;
        }
        const writable = await handle.createWritable();
        await writable.write(blob);
        await writable.close();
      } else {
        const objectUrl = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = objectUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(objectUrl);
      }

      await dismiss();
    } catch (error) {
      const message = error instanceof Error ? error.message : "Failed to save the file.";
      setErrorMessage(message);
      onError?.(message);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div
      className="manual-download-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="manual-download-title"
    >
      <div className="manual-download-modal__panel">
        <div className="manual-download-modal__body">
          <div className="manual-download-modal__icon" aria-hidden="true">
            <Download size={20} strokeWidth={2} />
          </div>
          <div className="manual-download-modal__info">
            <p className="manual-download-modal__label" id="manual-download-title">
              Save as
            </p>
            <p className="manual-download-modal__filename" title={filename}>
              {filename}
            </p>
            <p className="manual-download-modal__meta">{formatFileSize(pending.size)}</p>
            {errorMessage ? (
              <p className="manual-download-modal__error">{errorMessage}</p>
            ) : null}
          </div>
        </div>
        <div className="manual-download-modal__footer">
          <button
            type="button"
            className="ghost-button"
            onClick={() => void dismiss()}
            disabled={isSaving}
          >
            Cancel
          </button>
          <button
            type="button"
            className="manual-download-modal__save-btn"
            onClick={() => void saveAs()}
            disabled={isSaving}
            aria-busy={isSaving ? "true" : undefined}
          >
            {isSaving ? "Saving…" : "Save as…"}
          </button>
        </div>
      </div>
    </div>
  );
}
