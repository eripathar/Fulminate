import { driver, type Driver, type PopoverDOM } from "driver.js";
import { all, canClick, changeValue, dashboard, find, isModal, named, nav, visible, waitFor, type FilledFields, type GuideGroup, type GuideStep } from "./workflows";
import { cueTarget, prefersReducedMotion as reducedMotion } from "../../shared/utils/spotlightCue";

type Options = {
  showChooser: () => void;
  onClose: () => void;
  onOverview: () => void;
  completed: Set<string>;
};

type Session = {
  group: GuideGroup;
  launch: ReturnType<typeof nav>;
  steps: GuideStep[];
  filled: FilledFields;
  busy: boolean;
  justChose: boolean;
  openingDialog: boolean;
};

export function availableChoices(group: GuideGroup) {
  return group.choices.map((label) => ({ label, lookup: nav(label, group.selector) }))
    .filter((choice) => choice.lookup());
}

function button(label: string, click: () => void) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = "pill-button";
  element.textContent = label;
  element.addEventListener("click", click);
  return element;
}

function addProgress(parts: PopoverDOM, index: number, total: number) {
  const track = document.createElement("div");
  track.className = "fulminate-guide-progress";
  track.setAttribute("aria-hidden", "true");
  for (let position = 0; position < total; position++) {
    const segment = document.createElement("span");
    if (position <= index) segment.dataset.reached = "";
    if (position === index) segment.dataset.current = "";
    track.append(segment);
  }
  parts.wrapper.prepend(track);
}

export function createWalkthrough(options: Options) {
  const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined;
  const listeners = new AbortController();
  let disposed = false;
  let session: Session | undefined;
  let overlay: Driver | undefined;
  let ownedModal: HTMLElement | undefined;
  let pausePanel: HTMLElement | undefined;
  let popover: HTMLElement | undefined;
  let featuredTarget: HTMLElement | undefined;
  let stopCue: (() => void) | undefined;
  let opener: AbortController | undefined;
  let selection: { controls: HTMLElement[]; listeners: AbortController } | undefined;
  let noticeObserver: MutationObserver | undefined;
  const noticeMarkers = new Set<HTMLElement>();

  function showCue(target: Element) {
    stopCue?.();
    stopCue = cueTarget(target);
  }

  function destroyOverlay() {
    stopCue?.();
    stopCue = undefined;
    opener?.abort();
    opener = undefined;
    overlay?.destroy();
    overlay = undefined;
    popover = undefined;
    featuredTarget?.classList.remove("fulminate-guide-featured");
    featuredTarget = undefined;
  }

  function dismissSelection() {
    if (!selection) return;
    selection.listeners.abort();
    selection.controls.forEach((node) => node.classList.remove("fulminate-spotlight-choice"));
    selection = undefined;
    document.body.classList.remove("fulminate-guide-spotlight");
    destroyOverlay();
  }

  function leaveOwnedModal() {
    const modal = ownedModal;
    ownedModal = undefined;
    if (!modal?.isConnected) return;
    const close = all("button", modal).find((node) => canClick(node) &&
      /^Close( dialog| settings)?$/i.test((node.getAttribute("aria-label") || node.textContent || "").trim()));
    close?.click();
  }

  function limitNoticeControls() {
    document.body.classList.add("fulminate-guide-notices");
    const update = () => {
      for (const node of all(".notices-page button, .notices-page .notices-empty p")) {
        if (!node.textContent?.includes("Detailed Sync")) continue;
        node.classList.add("fulminate-guide-hide-detailed");
        noticeMarkers.add(node);
      }
    };
    noticeObserver = new MutationObserver(update);
    const root = document.getElementById("root");
    if (root) noticeObserver.observe(root, { childList: true, subtree: true, characterData: true });
    update();
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    const active = session;
    session = undefined;
    listeners.abort();
    dismissSelection();
    destroyOverlay();
    leaveOwnedModal();
    pausePanel?.remove();
    noticeObserver?.disconnect();
    for (const marker of noticeMarkers) marker.classList.remove("fulminate-guide-hide-detailed");
    document.body.classList.remove("fulminate-guide-notices", "fulminate-guide-transition");
    active?.filled.forEach(({ original, example }, field) => {
      field.classList.remove("fulminate-guide-filled");
      if (field.isConnected && field.value === example) changeValue(field, original);
    });
    requestAnimationFrame(() => {
      if (trigger?.isConnected && visible(trigger)) trigger.focus();
      else (named(document, "button", "Help") ?? named(document, "button", "Open workspace navigation"))?.focus();
    });
  }

  function close() {
    dispose();
    options.onClose();
  }

  function finish(active: Session) {
    options.completed.add(active.group.label);
    close();
    options.onOverview();
    const message = document.createElement("div");
    message.className = "fulminate-guide-completion";
    message.setAttribute("role", "status");
    document.body.append(message);
    message.textContent = active.group.label + " guide complete";
    window.setTimeout(() => message.remove(), 3200);
  }

  function pause(active: Session, index: number) {
    destroyOverlay();
    const panel = document.createElement("aside");
    panel.className = "fulminate-guide-resume";
    panel.setAttribute("aria-label", "Paused guided demo");
    const resume = button("Resume guide", () => {
      panel.remove();
      pausePanel = undefined;
      const next = active.steps[index + 1];
      void show(next?.scene === "result" && next.target() ? index + 1 : index);
    });
    panel.append(resume, button("End guide", close));
    document.body.append(panel);
    pausePanel = panel;
    resume.focus();
  }

  async function show(index: number) {
    const active = session;
    const step = active?.steps[index];
    if (!active || !step || active.busy || disposed) return;
    active.busy = true;
    const current = () => session === active && !disposed;
    destroyOverlay();
    leaveOwnedModal();
    try {
      if (step.scene === "dashboard" && !find(dashboard)) {
        options.onOverview();
        await waitFor(() => find(dashboard), 3, current);
      }
      if (step.scene === "page" && !find(active.group.page) && current()) {
        if (!active.justChose) {
          const launch = await waitFor(active.launch, 1.5, current);
          if (current() && canClick(launch)) launch.click();
        }
        await waitFor(() => find(active.group.page), 4, current);
      }
      active.justChose = false;
      if (!current()) return;

      if (step.followClick && active.openingDialog && step.ready) {
        active.openingDialog = false;
        const modal = await waitFor(step.ready, 2, current);
        if (current() && isModal(modal)) ownedModal = modal;
      }
      const target = await waitFor(step.target, step.scene === "result" ? 0 : 1.2, current);
      if (!current()) return;
      const filled = target ? step.fill?.(active.filled) : "";
      const liveTarget = step.target() || target;
      const canOpenNext = step.openNext && canClick(liveTarget);
      const description = [
        canOpenNext || !step.openNext ? step.description : "This option is unavailable here. Choose Next to continue.",
        filled,
        !liveTarget && !step.openNext ? step.absent || "This option is unavailable here." : "",
      ].filter(Boolean).join(" ");

      if (step.featured && liveTarget) {
        featuredTarget = liveTarget;
        featuredTarget.classList.add("fulminate-guide-featured");
      }

      const next = (openedManually = false) => {
        if (!current() || active.busy) return;
        if (step.openNext) {
          const control = step.target();
          if (!openedManually && !canClick(control)) {
            void show(index + 2);
            return;
          }
          active.openingDialog = true;
          document.body.classList.add("fulminate-guide-transition");
          destroyOverlay();
          if (!openedManually && canClick(control)) control.click();
        }
        void show(index + 1);
      };

      if (canOpenNext && liveTarget) {
        opener = new AbortController();
        liveTarget.addEventListener("click", () => queueMicrotask(() => next(true)), { signal: opener.signal });
      }
      overlay = driver({
        animate: !reducedMotion(),
        allowKeyboardControl: !step.interact,
        overlayClickBehavior: "none",
        overlayOpacity: .64,
        stagePadding: 5,
        stageRadius: 7,
        showProgress: true,
        progressText: (index + 1) + " of " + active.steps.length,
        popoverClass: "fulminate-live-guide",
        nextBtnText: "Next",
        prevBtnText: "Back",
        doneBtnText: "Finish",
        closeBtnLabel: "Exit guide",
        onPopoverRender: (parts) => {
          popover = parts.wrapper;
          addProgress(parts, index, active.steps.length);
          if (step.pause) parts.footerButtons.prepend(button("Use app", () => pause(active, index)));
        },
        onNextClick: () => next(),
        onPrevClick: () => { void show(active.steps[index - 1]?.followClick ? index - 2 : index - 1); },
        onDoneClick: () => finish(active),
        onCloseClick: close,
        steps: active.steps.map((_, position) => position === index ? {
          element: liveTarget,
          disableActiveInteraction: !step.interact && !canOpenNext,
          allowedElements: step.allowedElements,
          onHighlighted: (element) => { if (element) showCue(element); },
          popover: { title: step.title, description, side: step.featured && matchMedia("(min-width: 720px)").matches ? "right" : "bottom", align: "start" },
        } : {}),
      });
      document.body.classList.remove("fulminate-guide-transition");
      overlay.drive(index);
    } finally {
      active.busy = false;
      if (current()) document.body.classList.remove("fulminate-guide-transition");
    }
  }

  function backToChooser() {
    dismissSelection();
    options.showChooser();
  }

  function spotlightGroup(group: GuideGroup) {
    if (disposed) return;
    const choices = availableChoices(group);
    const control = choices[0]?.lookup();
    const target = group.label === "Notices" ? control : control?.closest<HTMLElement>(".dashboard-panel");
    if (!target || !control) {
      options.showChooser();
      return;
    }

    const controls = choices.map((choice) => choice.lookup()).filter((node): node is HTMLElement => Boolean(node));
    const selectionListeners = new AbortController();
    selection = { controls, listeners: selectionListeners };
    controls.forEach((node) => node.classList.add("fulminate-spotlight-choice"));
    document.body.classList.add("fulminate-guide-spotlight");

    document.addEventListener("click", (event) => {
      if (!(event.target instanceof Element) || popover?.contains(event.target)) return;
      const clicked = event.target.closest<HTMLButtonElement>("button");
      const choice = clicked && choices.find((pick) => pick.lookup() === clicked);
      if (!choice || !canClick(clicked)) {
        event.preventDefault();
        event.stopImmediatePropagation();
        return;
      }
      dismissSelection();
      session = {
        group, launch: choice.lookup, steps: group.steps(choice.label),
        busy: false, justChose: true, openingDialog: false, filled: new Map(),
      };
      if (group.label === "Notices") limitNoticeControls();
      queueMicrotask(() => { void show(1); });
    }, { capture: true, signal: selectionListeners.signal });

    overlay = driver({
      animate: !reducedMotion(),
      overlayClickBehavior: "none",
      overlayOpacity: .79,
      stagePadding: 6,
      stageRadius: 12,
      popoverClass: "fulminate-live-guide",
      showButtons: ["close"],
      closeBtnLabel: "Back to workflows",
      onCloseClick: backToChooser,
      onPopoverRender: (parts) => {
        popover = parts.wrapper;
        const back = button("Back to workflows", backToChooser);
        back.classList.add("fulminate-spotlight-back");
        parts.wrapper.append(back);
        requestAnimationFrame(() => { if (selection) control.focus(); });
      },
      steps: [{
        element: target,
        onHighlighted: (element) => { if (element) showCue(element); },
        popover: {
          title: group.label,
          description: group.label === "Notices" ? "Select Notice Status to continue." : "Choose an option in the highlighted section to continue.",
          side: "bottom",
          align: "start",
        },
      }],
    });
    overlay.drive();
  }

  document.addEventListener("keydown", (event) => {
    if (!overlay) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (selection) backToChooser();
      else close();
      return;
    }
    const appModal = find('[role="dialog"][aria-modal="true"]:not(.driver-popover)');
    if (event.key !== "Tab" || !popover || (!selection && !appModal)) return;
    const targets = [...all("button", popover), ...(selection?.controls ?? [])].filter((node) => canClick(node) && visible(node));
    if (!targets.length) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const index = targets.indexOf(document.activeElement as HTMLButtonElement);
    const next = index < 0 ? (event.shiftKey ? targets.length - 1 : 0) :
      (index + (event.shiftKey ? -1 : 1) + targets.length) % targets.length;
    targets[next].focus();
  }, { capture: true, signal: listeners.signal });

  return {
    choose(group: GuideGroup) { requestAnimationFrame(() => spotlightGroup(group)); },
    dispose,
  };
}
