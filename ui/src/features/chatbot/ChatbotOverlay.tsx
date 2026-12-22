import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { AssistantMode, ChatApprovalMode, ChatMessage, ConversationChoice, RouterOption } from "./records";

type ChatbotOverlayProps = {
  isOpen: boolean;
  messages: ChatMessage[];
  assistantMode: AssistantMode;
  approvalMode: ChatApprovalMode;
  routerOptions: RouterOption[];
  isBusy: boolean;
  busyLabel: string;
  canCancelBusy: boolean;
  hasPendingApproval: boolean;
  hasAutomationHold: boolean;
  clarificationChoices: ConversationChoice[];
  onClarificationChoice: (choice: ConversationChoice) => void;
  onClose: () => void;
  onSend: (message: string) => void;
  onApprove: () => void;
  onReject: () => void;
  onPauseAutomation: () => void;
  onCancelAutomation: () => void;
  onAssistantModeChange: (mode: AssistantMode) => void;
  onApprovalModeChange: (mode: ChatApprovalMode) => void;
  onRefreshModes: () => void;
  onCancelBusy: () => void;
};

export function ChatbotOverlay({
  isOpen,
  messages,
  assistantMode,
  approvalMode,
  routerOptions,
  isBusy,
  busyLabel,
  canCancelBusy,
  hasPendingApproval,
  hasAutomationHold,
  clarificationChoices,
  onClarificationChoice,
  onClose,
  onSend,
  onApprove,
  onReject,
  onPauseAutomation,
  onCancelAutomation,
  onAssistantModeChange,
  onApprovalModeChange,
  onRefreshModes,
  onCancelBusy,
}: ChatbotOverlayProps) {
  const [draft, setDraft] = useState("");
  const endRef = useRef<HTMLDivElement | null>(null);
  const approveRef = useRef<HTMLButtonElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const previouslyPending = useRef(false);
  const previouslyBusy = useRef(false);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, isBusy, isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    if (hasPendingApproval) {
      window.requestAnimationFrame(() => approveRef.current?.focus());
    } else if ((previouslyPending.current || previouslyBusy.current) && !isBusy) {
      window.requestAnimationFrame(() => composerRef.current?.focus());
    }
    previouslyPending.current = hasPendingApproval;
    previouslyBusy.current = isBusy;
  }, [hasPendingApproval, isBusy, isOpen]);

  if (!isOpen) {
    return null;
  }

  const submit = () => {
    const message = draft.trim();
    const isStopRequest = /^stop\b/i.test(message);
    if (!message || (isBusy && !isStopRequest)) {
      return;
    }
    setDraft("");
    onSend(message);
  };

  return (
    <aside
      className="chatbot-overlay"
      aria-label="Assistant"
      onKeyDown={(event) => {
        if (event.key === "Escape" && hasPendingApproval) {
          event.preventDefault();
          onReject();
        } else if (
          event.key === "Enter"
          && hasPendingApproval
          && event.target === approveRef.current
        ) {
          event.preventDefault();
          onApprove();
        }
      }}
    >
      <div className="chatbot-overlay__title-row">
        <strong>Assistant</strong>
        <button type="button" aria-label="Close assistant" onClick={onClose}>
          <X size={18} />
        </button>
      </div>
      <div className="chatbot-overlay__messages" aria-live="polite">
        {messages.map((message) => (
          <div key={message.id} className={`chatbot-message chatbot-message--${message.role}`}>
            {message.text}
          </div>
        ))}
        {isBusy ? (
          <div className="chatbot-overlay__routing" role="status" aria-label={busyLabel || "Assistant is responding"}>
            <span className="chatbot-overlay__typing" aria-hidden="true">
              <i />
              <i />
              <i />
              {busyLabel ? <span className="chatbot-overlay__typing-label" title={busyLabel}>{busyLabel}</span> : null}
            </span>
          </div>
        ) : null}
        <div ref={endRef} />
      </div>
      {hasPendingApproval ? (
        <div className="chatbot-overlay__approval">
          <button ref={approveRef} type="button" onClick={onApprove} disabled={isBusy}>Approve</button>
          <button type="button" onClick={onReject} disabled={isBusy}>Cancel</button>
        </div>
      ) : null}
      {hasAutomationHold ? (
        <div className="chatbot-overlay__approval" aria-label="Automated schedule options">
          <button type="button" onClick={onPauseAutomation} disabled={isBusy}>
            Pause after current item
          </button>
          <button type="button" onClick={onCancelAutomation} disabled={isBusy}>
            Cancel automated run
          </button>
        </div>
      ) : null}
      {clarificationChoices.length ? (
        <div className="chatbot-overlay__choices" aria-label="Client choices">
          {clarificationChoices.map((choice, index) => (
            <button key={choice.choice_id} type="button" onClick={() => onClarificationChoice(choice)}>
              <span>{index + 1}</span>
              {choice.label}
            </button>
          ))}
        </div>
      ) : null}
      <div className="chatbot-overlay__composer">
        <textarea
          ref={composerRef}
          value={draft}
          rows={1}
          disabled={isBusy || hasPendingApproval || hasAutomationHold}
          placeholder="Ask..."
          aria-label="Ask assistant a question"
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              submit();
            }
          }}
        />
        <button
          type="button"
          onClick={isBusy && canCancelBusy ? onCancelBusy : submit}
          disabled={isBusy ? !canCancelBusy : !draft.trim()}
        >
          {isBusy && canCancelBusy ? "Cancel" : isBusy ? "Working..." : "Send"}
        </button>
      </div>
      <div className="chatbot-overlay__settings" aria-label="Assistant settings">
        <label className="chatbot-overlay__mode">
          <span>Model</span>
          <div className="chatbot-overlay__mode-controls">
            <select
              aria-label="Assistant mode"
              value={assistantMode}
              disabled={isBusy}
              onFocus={onRefreshModes}
              onChange={(event) => onAssistantModeChange(event.target.value as AssistantMode)}
            >
              {routerOptions.map((option) => (
                <option key={option.mode} value={option.mode} disabled={!option.enabled}>
                  {option.label}
                  {option.state === "not_installed" ? " - Not installed" : ""}
                  {option.state === "unavailable" ? " - Ollama unavailable" : ""}
                </option>
              ))}
            </select>
            {/* <button
              type="button"
              aria-label="Refresh Assistant modes"
              title="Refresh Assistant modes"
              onClick={onRefreshModes}
              disabled={isBusy}
            >
              <RefreshCw size={16} />
            </button> */}
          </div>
        </label>
        <label className="chatbot-overlay__mode">
          <span>Approval</span>
          <select
            aria-label="Approval"
            value={approvalMode}
            disabled={isBusy}
            onChange={(event) => onApprovalModeChange(event.target.value as ChatApprovalMode)}
          >
            <option value="ask">Ask</option>
            <option value="smart">Smart</option>
            <option value="auto">Auto</option>
          </select>
        </label>
      </div>
    </aside>
  );
}
