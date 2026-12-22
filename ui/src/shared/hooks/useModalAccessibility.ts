import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE_SELECTOR = [
  "button:not([disabled])",
  "[href]",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(", ");

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (element) => !element.hasAttribute("disabled") && element.getAttribute("aria-hidden") !== "true",
  );
}

type UseModalAccessibilityOptions = {
  onClose?: () => void;
  closeOnEscape?: boolean;
  closeOnHistoryBack?: boolean;
  enabled?: boolean;
  fallbackFocusRef?: RefObject<HTMLElement | null>;
};

export function useModalAccessibility<T extends HTMLElement>({
  onClose,
  closeOnEscape = true,
  closeOnHistoryBack = false,
  enabled = true,
  fallbackFocusRef,
}: UseModalAccessibilityOptions = {}) {
  const containerRef = useRef<T | null>(null);
  const onCloseRef = useRef(onClose);
  const closeOnEscapeRef = useRef(closeOnEscape);

  useEffect(() => {
    onCloseRef.current = onClose;
    closeOnEscapeRef.current = closeOnEscape;
  }, [onClose, closeOnEscape]);

  useEffect(() => {
    if (!enabled) {
      return;
    }
    const previousFocus = document.activeElement;
    const container = containerRef.current;
    if (!container) {
      return;
    }

    const focusable = getFocusableElements(container);
    (focusable[0] ?? container).focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      const modal = containerRef.current;
      if (!modal) {
        return;
      }

      const dialogs = Array.from(
        document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"], [role="alertdialog"][aria-modal="true"]'),
      );
      if (dialogs.length > 1 && dialogs[dialogs.length - 1] !== modal) {
        return;
      }

      const close = onCloseRef.current;
      if (event.key === "Escape" && closeOnEscapeRef.current && close) {
        event.preventDefault();
        close();
        return;
      }

      if (event.key !== "Tab") {
        return;
      }

      const focusTargets = getFocusableElements(modal);
      if (focusTargets.length === 0) {
        event.preventDefault();
        modal.focus();
        return;
      }

      const first = focusTargets[0];
      const last = focusTargets[focusTargets.length - 1];
      const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;

      if (!active || !modal.contains(active)) {
        event.preventDefault();
        first.focus();
        return;
      }

      if (event.shiftKey && active === first) {
        event.preventDefault();
        last.focus();
        return;
      }

      if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected && !container.contains(previousFocus)) {
        previousFocus.focus();
        if (previousFocus !== document.body && document.activeElement === previousFocus) return;
      }
      fallbackFocusRef?.current?.focus();
    };
  }, [enabled, fallbackFocusRef]);

  useEffect(() => {
    if (!enabled || !closeOnHistoryBack || !onClose) {
      return;
    }

    const marker = `fulminate-modal-${Date.now()}-${Math.random()}`;
    const currentState = window.history.state;
    const state = currentState && typeof currentState === "object" ? currentState : {};
    window.history.pushState({ ...state, fulminateModalMarker: marker }, "", window.location.href);

    const handlePopState = (event: PopStateEvent) => {
      const dialogs = Array.from(
        document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"], [role="alertdialog"][aria-modal="true"]'),
      );
      if (dialogs.length > 1 && dialogs[dialogs.length - 1] !== containerRef.current) {
        return;
      }
      if (event.state?.fulminateModalMarker !== marker) {
        onCloseRef.current?.();
      }
    };

    window.addEventListener("popstate", handlePopState);
    return () => {
      window.removeEventListener("popstate", handlePopState);
    };
  }, [closeOnHistoryBack, enabled]);

  return containerRef;
}
