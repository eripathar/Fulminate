import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchChatApprovalMode,
  fetchRouterOptions,
  saveAssistantMode,
  saveChatApprovalModeCas,
} from "./api";
import type {
  AssistantMode,
  ChatApprovalMode,
  ChatRole,
  RouterOption,
} from "./records";

const INITIAL_OPTIONS: RouterOption[] = [
  { mode: "custom", label: "Custom", state: "available", enabled: true },
  {
    mode: "function_gemma",
    label: "Function Gemma",
    state: "needs_tuning",
    enabled: false,
  },
  { mode: "gemma4_e2b", label: "Gemma 4 E2B", state: "checking", enabled: false },
  { mode: "chat_llm", label: "LFM 2.5 Thinking", state: "checking", enabled: false },
];

export function useAssistantPreferences(
  isOpen: boolean,
  append: (role: ChatRole, text: string) => void,
) {
  const [assistantMode, setAssistantMode] = useState<AssistantMode>("custom");
  const [approvalMode, setApprovalMode] = useState<ChatApprovalMode>("ask");
  const [routerOptions, setRouterOptions] = useState<RouterOption[]>(INITIAL_OPTIONS);
  const optionsLoaded = useRef(false);

  const refreshRouterOptions = useCallback(() => {
    setRouterOptions((current) => current.map((option) => (
      option.mode === "gemma4_e2b" || option.mode === "chat_llm"
        ? { ...option, state: "checking", enabled: false }
        : option
    )));
    void fetchRouterOptions().then((response) => {
      setRouterOptions(response.options);
      setAssistantMode((current) => {
        const enabled = response.options.some(
          (option) => option.mode === current && option.enabled,
        );
        const next = optionsLoaded.current && enabled ? current : response.assistantMode;
        optionsLoaded.current = true;
        return next;
      });
    }).catch(() => {
      setRouterOptions((current) => current.map((option) => (
        option.mode === "gemma4_e2b" || option.mode === "chat_llm"
          ? { ...option, state: "unavailable", enabled: false }
          : option
      )));
      setAssistantMode("custom");
    });
  }, []);

  useEffect(() => {
    refreshRouterOptions();
    void fetchChatApprovalMode().then(setApprovalMode).catch(() => setApprovalMode("ask"));
  }, [refreshRouterOptions]);

  useEffect(() => {
    if (isOpen) refreshRouterOptions();
  }, [isOpen, refreshRouterOptions]);

  const changeAssistantMode = useCallback((mode: AssistantMode) => {
    setAssistantMode(mode);
    void saveAssistantMode(mode)
      .then(() => append(
        "system",
        `Model changed to ${routerOptions.find((item) => item.mode === mode)?.label ?? mode}.`,
      ))
      .catch((error) => {
        setAssistantMode("custom");
        append("assistant", error instanceof Error ? error.message : "Could not save Model.");
      });
  }, [append, routerOptions]);

  const changeApprovalMode = useCallback((mode: ChatApprovalMode) => {
    const previous = approvalMode;
    if (mode === "auto" && !window.confirm(
      "Auto Approval can start eligible downloads immediately. Continue?",
    )) return;
    setApprovalMode(mode);
    void saveChatApprovalModeCas(mode, previous).then((saved) => {
      setApprovalMode(saved);
      const label = saved === "ask"
        ? "Ask for Approval"
        : saved === "smart" ? "Smart Approval" : "Auto Approval";
      append("system", `Approval changed to ${label}.`);
    }).catch(async (error) => {
      try {
        setApprovalMode(await fetchChatApprovalMode());
      } catch {
        setApprovalMode("ask");
      }
      append("assistant", error instanceof Error ? error.message : "Could not save Approval.");
    });
  }, [append, approvalMode]);

  return {
    approvalMode,
    assistantMode,
    changeApprovalMode,
    changeAssistantMode,
    refreshRouterOptions,
    routerOptions,
  };
}
