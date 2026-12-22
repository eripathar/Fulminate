import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Puzzle } from "lucide-react";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { isRemoteBrowser } from "../../../api/runtimeMode";

type PortalWorkflowModalProps = {
  mode: "login_connecting" | "login_waiting" | "login_verifying" | "manual_login" | "password_expired" | "automation_rejected" | "cdp_adopt_credentials" | "cdp_login" | "cdp_close_choice" | "profile_confirm" | "profile_sync" | "income_tax_status" | "income_tax_complete" | "income_tax_dual_login";
  title: string;
  message: string;
  detail?: string;
  details?: string[];
  statusLabel?: string;
  isBusy?: boolean;
  warning?: string;
  portalLabel?: string;
  requirementLabel?: string;
  autoDeclineSeconds?: number;
  onClose?: () => void;
  onConfirmYes?: () => void;
  onConfirmNo?: () => void;
  onManualContinue?: () => void;
  onCancelManual?: () => void;
  onStartCdpLogin?: () => void;
  onStartCdpAdoption?: () => void;
  onSubmitCdpAdoptionCredentials?: (username: string, password: string) => void;
  onImportCdpLogin?: () => void;
  onCloseCdpBrowser?: () => void;
  onKeepCdpBrowser?: () => void;
  onOverrideDualLogin?: () => void;
  onTryNow?: () => void;
  onOpenFolder?: () => void;
  onMinimize?: () => void;
  onUpdatePassword?: () => void;
};

export function PortalWorkflowModal({
  mode,
  title,
  message,
  detail = "",
  isBusy = false,
  warning = "",
  details = [],
  statusLabel = "",
  portalLabel = "GST Portal",
  requirementLabel = "",
  autoDeclineSeconds = 0,
  onClose,
  onConfirmYes,
  onConfirmNo,
  onManualContinue,
  onCancelManual,
  onStartCdpLogin,
  onStartCdpAdoption,
  onSubmitCdpAdoptionCredentials,
  onImportCdpLogin,
  onCloseCdpBrowser,
  onKeepCdpBrowser,
  onOverrideDualLogin,
  onTryNow,
  onOpenFolder,
  onMinimize,
  onUpdatePassword,
}: PortalWorkflowModalProps) {
  const [secondsUntilDecline, setSecondsUntilDecline] = useState(autoDeclineSeconds);
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const [adoptionUsername, setAdoptionUsername] = useState("");
  const [adoptionPassword, setAdoptionPassword] = useState("");
  const isGstLogin = mode === "login_connecting" || mode === "login_waiting" || mode === "login_verifying";
  const requestClose = () => {
    if (isGstLogin) {
      setConfirmingCancel(true);
      return;
    }
    onClose?.();
  };
  const closeOnEscape = isGstLogin || mode === "profile_confirm" || mode === "manual_login" || mode === "automation_rejected" || mode === "cdp_adopt_credentials" || mode === "cdp_close_choice" || mode === "income_tax_status" || mode === "income_tax_complete" || mode === "income_tax_dual_login";
  const modalRef = useModalAccessibility<HTMLElement>({ onClose: requestClose, closeOnEscape });

  useEffect(() => {
    setSecondsUntilDecline(autoDeclineSeconds);
    if (mode !== "profile_confirm" || autoDeclineSeconds <= 0 || !onConfirmNo) {
      return;
    }

    const timerId = window.setInterval(() => {
      setSecondsUntilDecline((remaining) => {
        if (remaining <= 1) {
          window.clearInterval(timerId);
          onConfirmNo();
          return 0;
        }
        return remaining - 1;
      });
    }, 1000);
    return () => window.clearInterval(timerId);
  }, [autoDeclineSeconds, mode, onConfirmNo]);

  useEffect(() => {
    setConfirmingCancel(false);
  }, [mode]);
  useEffect(() => {
    if (mode !== "cdp_adopt_credentials") {
      setAdoptionUsername("");
      setAdoptionPassword("");
    }
  }, [mode]);
  const displayedTitle =
    message === "Password Expired. Reset password and update it."
      ? "Session Warning"
      : title;
  const flowLabel =
    mode === "manual_login"
      ? "Manual login"
      : mode === "automation_rejected" || mode === "cdp_adopt_credentials" || mode === "cdp_login"
        ? "System browser login"
        : mode === "cdp_close_choice"
          ? "System browser"
          : mode === "income_tax_status"
            ? "Download status"
          : mode === "income_tax_dual_login"
            ? "Dual login"
          : mode === "income_tax_complete"
            ? "Download complete"
          : mode === "profile_confirm"
            ? requirementLabel || "Profile check"
          : mode === "profile_sync"
              ? "Profile sync"
              : "Portal login";
  const loginStatus = mode === "login_connecting" ? "Connecting to GST portal" : mode === "login_waiting" ? "Complete your login" : "Verifying login";
  const content = (
    <div className="downloads-modal-shell" role="presentation" onMouseDown={(event) => { if (isGstLogin && event.target === event.currentTarget) requestClose(); }}>
      <section
        ref={modalRef}
        aria-labelledby="portal-workflow-title"
        aria-modal="true"
        className={`downloads-modal${mode === "manual_login" ? " portal-workflow-modal--manual" : ""}${isGstLogin ? " portal-login-modal" : ""}`}
        role="dialog"
        tabIndex={-1}
      >
        {!isGstLogin ? <header className="downloads-modal__header">
          <div>
            {mode === "manual_login" ? (
              <div className="portal-workflow-modal__title-row">
                <Puzzle aria-hidden="true" size={18} strokeWidth={2} />
                <h2 id="portal-workflow-title">GST Portal Login</h2>
              </div>
            ) : (
              <>
                <p className="downloads-modal__eyebrow">
                  {mode === "profile_sync" ? "Client Profile" : portalLabel}
                </p>
                <h2 id="portal-workflow-title">{displayedTitle}</h2>
              </>
            )}
          </div>
          {mode !== "manual_login" ? (
            <button className="ghost-button" type="button" onClick={confirmingCancel ? () => setConfirmingCancel(false) : requestClose}>
              Close
            </button>
          ) : null}
        </header> : null}

        {isGstLogin ? (
          <>
            <div className="downloads-modal__body portal-login-modal__body" aria-live="polite">
              {confirmingCancel ? (
                <div className="portal-login-modal__cancel-copy">
                  <h2 id="portal-workflow-title">Cancel login?</h2>
                  <p>This will stop the current GST portal login.</p>
                </div>
              ) : (
                <div className="portal-login-modal__state" key={mode}>
                  <h2 id="portal-workflow-title">{loginStatus}{mode !== "login_waiting" ? <span className="portal-login-modal__dots" aria-hidden="true">...</span> : null}</h2>
                  <p>{mode === "login_connecting" ? "Please wait while the portal opens." : mode === "login_waiting" ? (isRemoteBrowser() ? "Complete GST login on the runtime machine, then confirm here." : "Have you completed login in the GST portal?") : "Checking your portal session..."}</p>
                </div>
              )}
            </div>
            {confirmingCancel || mode !== "login_verifying" ? <footer className="downloads-modal__footer portal-login-modal__footer">
              {confirmingCancel ? <><button className="ghost-button" type="button" onClick={() => setConfirmingCancel(false)}>Keep waiting</button><button className="downloads-primary-button" type="button" onClick={onClose}>Cancel login</button></> : null}
              {!confirmingCancel && mode === "login_connecting" ? <button className="ghost-button" type="button" onClick={onMinimize}>Minimize</button> : null}
              {!confirmingCancel && mode === "login_waiting" ? <><button className="ghost-button" type="button">Not yet</button><button className="downloads-primary-button" type="button" onClick={onManualContinue}>Yes, continue</button></> : null}
            </footer> : null}
          </>
        ) : <>
        <div className="downloads-modal__body">
          {mode !== "manual_login" ? (
            <div className="downloads-modal__stats">
              <div>
                <span>Status</span>
                <strong>
                  {isBusy
                    ? "Running"
                    : statusLabel
                      ? statusLabel
                    : mode === "income_tax_complete"
                      ? "Download complete"
                      : mode === "income_tax_status"
                        ? "Action required"
                        : "Waiting"}
                </strong>
              </div>
            </div>
          ) : null}
          <p className="downloads-modal__message">{message}</p>
          {detail ? <p className="downloads-modal__message">{detail}</p> : null}
          {details.length ? (
            <div className="downloads-modal__errors">
              {details.map((line) => (
                <p key={line}>{line}</p>
              ))}
            </div>
          ) : null}
          {warning ? (
            <div className="downloads-modal__errors">
              <p>{warning}</p>
            </div>
          ) : null}
          {mode === "cdp_adopt_credentials" ? (
            <div className="portal-cdp-adoption-form">
              <label htmlFor="portal-cdp-adoption-username">GST portal username</label>
              <input id="portal-cdp-adoption-username" autoComplete="off" value={adoptionUsername} onChange={(event) => setAdoptionUsername(event.target.value)} />
              <label htmlFor="portal-cdp-adoption-password">GST portal password</label>
              <input id="portal-cdp-adoption-password" name="gst-portal-password" type="password" autoComplete="off" value={adoptionPassword} onChange={(event) => setAdoptionPassword(event.target.value)} />
            </div>
          ) : null}
        </div>

        {mode === "profile_confirm" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" type="button" onClick={onConfirmNo}>
              {secondsUntilDecline > 0 ? `No (${secondsUntilDecline})` : "No"}
            </button>
            <button className="downloads-primary-button" type="button" onClick={onConfirmYes}>
              Yes
            </button>
          </footer>
        ) : null}

        {mode === "manual_login" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" type="button" onClick={onCancelManual}>
              Cancel
            </button>
            <button className="downloads-primary-button" type="button" onClick={onManualContinue}>
              Logged In, Continue
            </button>
          </footer>
        ) : null}

        {mode === "password_expired" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" type="button" onClick={onClose}>Later</button>
            <button className="downloads-primary-button" type="button" onClick={onUpdatePassword}>Update Password</button>
          </footer>
        ) : null}

        {mode === "automation_rejected" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" type="button" onClick={onClose}>
              Cancel
            </button>
            <button className="ghost-button" type="button" onClick={onStartCdpLogin}>
              Import into Automated Browser
            </button>
            <button className="downloads-primary-button" type="button" onClick={onStartCdpAdoption}>
              Continue in System Browser
            </button>
          </footer>
        ) : null}

        {mode === "cdp_adopt_credentials" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" type="button" onClick={onClose}>Cancel</button>
            <button className="downloads-primary-button" type="button" disabled={isBusy || !adoptionUsername.trim() || !adoptionPassword || !onSubmitCdpAdoptionCredentials} onClick={() => {
              const username = adoptionUsername.trim();
              const password = adoptionPassword;
              setAdoptionUsername("");
              setAdoptionPassword("");
              onSubmitCdpAdoptionCredentials?.(username, password);
            }}>
              {isBusy ? "Continuing..." : "Continue"}
            </button>
          </footer>
        ) : null}

        {mode === "cdp_login" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" type="button" onClick={onClose}>
              Cancel
            </button>
            <button className="downloads-primary-button" type="button" disabled={isBusy} onClick={onImportCdpLogin}>
              Logged In, Continue
            </button>
          </footer>
        ) : null}

        {mode === "cdp_close_choice" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" type="button" onClick={onKeepCdpBrowser}>
              Keep Open
            </button>
            <button className="downloads-primary-button" type="button" onClick={onCloseCdpBrowser}>
              Close Browser
            </button>
          </footer>
        ) : null}

        {mode === "profile_sync" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" disabled type="button">
              Syncing...
            </button>
          </footer>
        ) : null}

        {mode === "income_tax_status" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" disabled={isBusy} type="button" onClick={onClose}>
              Close
            </button>
            {onTryNow ? (
              <button className="downloads-primary-button" disabled={isBusy} type="button" onClick={onTryNow}>
                {isBusy ? "Trying..." : "Try Now"}
              </button>
            ) : null}
          </footer>
        ) : null}

        {mode === "income_tax_dual_login" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" disabled={isBusy} type="button" onClick={onClose}>
              Close
            </button>
            <button className="downloads-primary-button" disabled={isBusy} type="button" onClick={onOverrideDualLogin}>
              {isBusy ? "Overriding..." : "Override"}
            </button>
          </footer>
        ) : null}

        {mode === "income_tax_complete" ? (
          <footer className="downloads-modal__footer">
            <button className="ghost-button" disabled={isBusy} type="button" onClick={onClose}>
              Close
            </button>
            <button className="downloads-primary-button" disabled={isBusy || !onOpenFolder} type="button" onClick={onOpenFolder}>
              Open Folder
            </button>
          </footer>
        ) : null}
        </>}
      </section>
    </div>
  );

  if (typeof document === "undefined") {
    return content;
  }

  return createPortal(content, document.body);
}
