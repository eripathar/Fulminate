import { useState } from "react";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import type { BrowserChoice, BrowserRuntimeStatus } from "./records";

type PlaywrightRuntimePromptModalProps = {
  runtimeStatus: BrowserRuntimeStatus;
  isBusy: boolean;
  canCancel: boolean;
  isCancelling: boolean;
  onCancelDownload: () => Promise<void>;
  actionError: string;
  onClose: () => void;
  onDownload: (suppressPrompt: boolean) => Promise<void>;
  onProceedWithSystemBrowser: (browserChoice: Extract<BrowserChoice, "edge" | "chrome">, suppressPrompt: boolean) => Promise<void>;
};

export function PlaywrightRuntimePromptModal({
  runtimeStatus,
  isBusy,
  canCancel,
  isCancelling,
  onCancelDownload,
  actionError,
  onClose,
  onDownload,
  onProceedWithSystemBrowser,
}: PlaywrightRuntimePromptModalProps) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, closeOnEscape: true });
  const [suppressPrompt, setSuppressPrompt] = useState(false);

  return (
    <div
      className="global-settings-modal__backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget && !isBusy) {
          onClose();
        }
      }}
    >
      <section
        ref={modalRef}
        aria-labelledby="playwright-runtime-title"
        aria-modal="true"
        className="global-settings-modal glass-panel"
        role="dialog"
        tabIndex={-1}
      >
        <div className="glass-panel__shine" />
        <header className="global-settings-modal__header">
          <div>
            <p className="global-settings-modal__eyebrow">Browser Runtime</p>
            <h2 id="playwright-runtime-title">Playwright Chromium is missing</h2>
          </div>
        </header>

        <div className="global-settings-modal__body">
          <p className="global-settings-modal__message">
            Playwright Chromium is recommended for best stability in portal automation. You can download it now, or continue
            with a system browser.
          </p>

          <div className="global-settings-modal__conflict">
            <button className="pill-button" type="button" disabled={isBusy} onClick={() => void onDownload(suppressPrompt)}>
              {isBusy ? <><span className="global-settings-modal__spinner" aria-hidden="true" /> Downloading...</> : "Download Playwright Chromium"}
            </button>
            {isBusy && canCancel ? (
              <button className="ghost-button" type="button" disabled={isCancelling} onClick={() => void onCancelDownload()}>
                {isCancelling ? "Cancelling..." : "Cancel download"}
              </button>
            ) : null}
            {runtimeStatus.systemEdgeAvailable ? (
              <button className="ghost-button" type="button" disabled={isBusy} onClick={() => void onProceedWithSystemBrowser("edge", suppressPrompt)}>
                Proceed with system Edge
              </button>
            ) : null}
            {runtimeStatus.systemChromeAvailable ? (
              <button className="ghost-button" type="button" disabled={isBusy} onClick={() => void onProceedWithSystemBrowser("chrome", suppressPrompt)}>
                Proceed with system Chrome
              </button>
            ) : null}
          </div>

          {isBusy ? <p className="global-settings-modal__download-status" role="status">Downloading Playwright Chromium...</p> : null}

          <label className="global-settings-modal__checkbox">
            <input
              type="checkbox"
              checked={suppressPrompt}
              disabled={isBusy}
              onChange={(event) => setSuppressPrompt(event.target.checked)}
            />
            <span>Don&apos;t ask again when Playwright Chromium is missing.</span>
          </label>

          {actionError ? <div className="client-modal__error">{actionError}</div> : null}
        </div>
      </section>
    </div>
  );
}
