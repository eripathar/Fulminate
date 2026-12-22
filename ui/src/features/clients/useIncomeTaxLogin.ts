import { useCallback, useEffect, useState } from "react";
import type { ClientRecord } from "./records";
import {
  cancelIncomeTaxLogin,
  continueIncomeTaxLogin,
  getIncomeTaxLoginStatus,
  startIncomeTaxLogin,
  type IncomeTaxCredentialKind,
} from "./incomeTaxApi";

type StatusPoster = (
  category: "LOGIN_STATUS" | "GENERAL_ERROR",
  message: string,
) => void;

const INCOME_TAX_BROWSER_CLOSE_POLL_MS = 5_000;

type DualLoginPrompt = {
  loginId: string;
  label: string;
  message: string;
  isBusy: boolean;
};

export function useIncomeTaxLogin(
  postStatus: StatusPoster,
  selectedClient: ClientRecord | null = null,
  onConnectionLabelChange?: (label: string) => void,
) {
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [loginId, setLoginId] = useState("");
  const [loginState, setLoginState] = useState<"logged_in" | "not_connected">("not_connected");
  const [activeClientId, setActiveClientId] = useState("");
  const [activeCredentialLoginId, setActiveCredentialLoginId] = useState("");
  const [activeCredentialUsername, setActiveCredentialUsername] = useState("");
  const [credentialKind, setCredentialKind] = useState<IncomeTaxCredentialKind>("income_tax");
  const [browserOpen, setBrowserOpen] = useState(false);
  const [dualLoginPrompt, setDualLoginPrompt] = useState<DualLoginPrompt | null>(null);

  const login = useCallback(async (client: ClientRecord, kind: IncomeTaxCredentialKind) => {
    const key = `${client.username}:${kind}`;
    const label = kind === "tds" ? "Income Tax TDS" : "Income Tax";
    const portalType = kind === "tds" ? "TDS" : "IT";
    const credential = client.logins.find(
      (item) => item.portalType === portalType && item.status === "active",
    );
    const credentialUsername = credential?.username ?? (kind === "tds" ? client.itTdsLogin : client.itLogin);
    setActiveKey(key);
    setMessage(`${label} login is starting...`);
    setLoginState("not_connected");

    try {
      const result = await startIncomeTaxLogin(credential?.loginId ?? "", credentialUsername, kind);
      if (result.state === "confirmation_required") {
        setLoginId(result.loginId);
        setLoginState("not_connected");
        setActiveClientId(client.clientId);
        setActiveCredentialLoginId(credential?.loginId ?? "");
        setActiveCredentialUsername(credentialUsername);
        setCredentialKind(kind);
        setBrowserOpen(Boolean(result.loginId));
        setDualLoginPrompt({
          loginId: result.loginId,
          label,
          message: result.message || "Dual Login detected. This client may already be logged in elsewhere.",
          isBusy: false,
        });
        setMessage(result.message);
        onConnectionLabelChange?.("Not connected");
        postStatus("LOGIN_STATUS", result.message);
        return result;
      }

      setLoginId(result.loginId);
      setLoginState(result.state === "logged_in" ? "logged_in" : "not_connected");
      setActiveClientId(client.clientId);
      setActiveCredentialLoginId(credential?.loginId ?? "");
      setActiveCredentialUsername(credentialUsername);
      setCredentialKind(kind);
      setDualLoginPrompt(null);
      setBrowserOpen(Boolean(result.loginId) && (result.state === "logged_in" || result.state === "manual_action_required"));
      onConnectionLabelChange?.(result.state === "logged_in" ? "Connected" : "Not connected");
      setMessage(result.state === "logged_in" ? "" : result.message);
      postStatus(
        result.state === "logged_in" || result.state === "manual_action_required" ? "LOGIN_STATUS" : "GENERAL_ERROR",
        result.message,
      );
      return result;
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : `${label} login failed.`;
      setMessage(errorMessage);
      postStatus("GENERAL_ERROR", errorMessage);
      return null;
    } finally {
      setActiveKey(null);
    }
  }, [onConnectionLabelChange, postStatus]);

  useEffect(() => {
    if (!selectedClient || !activeClientId) {
      return;
    }
    if (selectedClient.clientId === activeClientId) {
      return;
    }
    setLoginId("");
    setLoginState("not_connected");
    setMessage("");
    setBrowserOpen(false);
    setActiveClientId("");
    setActiveCredentialLoginId("");
    setActiveCredentialUsername("");
    setDualLoginPrompt(null);
    onConnectionLabelChange?.("Not connected");
  }, [activeClientId, onConnectionLabelChange, selectedClient]);

  const overrideDualLogin = useCallback(async () => {
    if (!dualLoginPrompt) {
      return;
    }
    setDualLoginPrompt((current) => current ? { ...current, isBusy: true } : current);
    try {
      const result = await continueIncomeTaxLogin(dualLoginPrompt.loginId);
      setLoginId(result.loginId);
      setLoginState(result.state === "logged_in" ? "logged_in" : "not_connected");
      setBrowserOpen(Boolean(result.loginId) && (result.state === "logged_in" || result.state === "manual_action_required" || result.state === "confirmation_required"));
      setMessage(result.state === "logged_in" ? "" : result.message);
      onConnectionLabelChange?.(result.state === "logged_in" ? "Connected" : "Not connected");
      postStatus(
        result.state === "logged_in" || result.state === "manual_action_required" || result.state === "confirmation_required" ? "LOGIN_STATUS" : "GENERAL_ERROR",
        result.message,
      );
      if (result.state === "confirmation_required") {
        setDualLoginPrompt((current) => current ? { ...current, message: result.message, isBusy: false } : current);
      } else {
        setDualLoginPrompt(null);
      }
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : "Income Tax dual-login override failed.";
      setMessage(errorMessage);
      setDualLoginPrompt((current) => current ? { ...current, message: errorMessage, isBusy: false } : current);
      postStatus("GENERAL_ERROR", errorMessage);
    }
  }, [dualLoginPrompt, onConnectionLabelChange, postStatus]);

  const closeDualLogin = useCallback(async () => {
    const prompt = dualLoginPrompt;
    setDualLoginPrompt(null);
    if (prompt?.loginId) {
      await cancelIncomeTaxLogin(prompt.loginId).catch(() => undefined);
    }
    setLoginId("");
    setLoginState("not_connected");
    setBrowserOpen(false);
    setMessage(prompt ? `${prompt.label} login cancelled. The existing portal session was not replaced.` : "");
    onConnectionLabelChange?.("Not connected");
  }, [dualLoginPrompt, onConnectionLabelChange]);

  useEffect(() => {
    if (!loginId || !browserOpen || !activeClientId) {
      return;
    }

    const intervalId = window.setInterval(() => {
      void getIncomeTaxLoginStatus(
        loginId,
        activeCredentialLoginId,
        activeCredentialUsername,
        credentialKind,
      )
        .then((status) => {
          if (status.state === "confirmation_required") {
            setLoginId(status.loginId);
            setLoginState("not_connected");
            setBrowserOpen(status.browserOpen);
            setDualLoginPrompt((current) => current ?? {
              loginId: status.loginId,
              label: credentialKind === "tds" ? "Income Tax TDS" : "Income Tax",
              message: status.message,
              isBusy: false,
            });
            onConnectionLabelChange?.("Not connected");
            return;
          }
          if (status.state === "logged_in" || status.state === "manual_action_required") {
            setLoginId(status.loginId);
            setLoginState(status.state === "logged_in" ? "logged_in" : "not_connected");
            setBrowserOpen(status.browserOpen);
            if (status.state === "logged_in") {
              setDualLoginPrompt(null);
              setMessage("");
            }
            onConnectionLabelChange?.(status.state === "logged_in" ? "Connected" : "Not connected");
            return;
          }
          setLoginId("");
          setLoginState("not_connected");
          setBrowserOpen(false);
          setMessage(status.message);
          setDualLoginPrompt(null);
          onConnectionLabelChange?.("Not connected");
          postStatus(status.state === "error" ? "GENERAL_ERROR" : "LOGIN_STATUS", status.message);
        })
        .catch((error) => {
          const errorMessage = error instanceof Error ? error.message : "Income Tax browser status check failed.";
          setLoginId("");
          setLoginState("not_connected");
          setBrowserOpen(false);
          setMessage(errorMessage);
          setDualLoginPrompt(null);
          onConnectionLabelChange?.("Not connected");
          postStatus("GENERAL_ERROR", errorMessage);
        });
    }, INCOME_TAX_BROWSER_CLOSE_POLL_MS);

    return () => window.clearInterval(intervalId);
  }, [
    activeClientId,
    activeCredentialLoginId,
    activeCredentialUsername,
    browserOpen,
    credentialKind,
    loginId,
    onConnectionLabelChange,
    postStatus,
  ]);

  return {
    activeKey,
    message,
    loginId: loginState === "logged_in" ? loginId : "",
    browserOpen,
    dualLoginPrompt,
    login,
    overrideDualLogin,
    closeDualLogin,
  };
}
