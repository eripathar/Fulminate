import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";

const INTERACTIVE_SELECTOR = "button, a, input, textarea, select, [data-no-drag]";
const splashRoot = document.body;
const loadingView = document.querySelector<HTMLElement>("[data-splash-loading]");
const duplicatePrompt = document.querySelector<HTMLElement>("[data-duplicate-prompt]");
const minimizeControl = document.querySelector<HTMLElement>("[data-minimize-control]");
const openAnotherButton = document.querySelector<HTMLButtonElement>("[data-open-another]");
const cancelButton = document.querySelector<HTMLButtonElement>("[data-cancel-launch]");
let duplicateMode = false;
let decisionStarted = false;

splashRoot.addEventListener("mousedown", (event) => {
  if (event.button !== 0) {
    return;
  }

  const target = event.target;
  if (target instanceof Element && target.closest(INTERACTIVE_SELECTOR)) {
    return;
  }

  event.preventDefault();
  void getCurrentWindow().startDragging();
});

const tauri = window.__TAURI_INTERNALS__;
const label = tauri && tauri.metadata && tauri.metadata.currentWindow ? tauri.metadata.currentWindow.label : "splashscreen";

async function invokeWindow(command: string): Promise<void> {
  if (!tauri || typeof tauri.invoke !== "function") {
    return;
  }
  try {
    await tauri.invoke(`plugin:window|${command}`, { label });
  } catch {
    // Ignore splash control failures and keep startup flow alive.
  }
}

document.querySelectorAll<HTMLElement>("[data-window-action]").forEach((element) => {
  element.addEventListener("click", () => {
    const command = element.getAttribute("data-window-action");
    if (!command) {
      return;
    }
    if (command === "close" && duplicateMode) {
      void cancelDuplicateLaunch();
      return;
    }
    void invokeWindow(command);
  });
});

function showDuplicatePrompt(): void {
  duplicateMode = true;
  if (loadingView) loadingView.hidden = true;
  if (duplicatePrompt) duplicatePrompt.hidden = false;
  if (minimizeControl) minimizeControl.hidden = true;
  window.requestAnimationFrame(() => cancelButton?.focus());
}

function showLoadingView(): void {
  duplicateMode = false;
  if (duplicatePrompt) duplicatePrompt.hidden = true;
  if (loadingView) loadingView.hidden = false;
  if (minimizeControl) minimizeControl.hidden = false;
}

async function openAnother(): Promise<void> {
  if (!duplicateMode || decisionStarted) return;
  decisionStarted = true;
  if (openAnotherButton) openAnotherButton.disabled = true;
  if (cancelButton) cancelButton.disabled = true;
  showLoadingView();
  try {
    await invoke<boolean>("open_duplicate_launch");
  } catch {
    await getCurrentWindow().close();
  }
}

async function cancelDuplicateLaunch(): Promise<void> {
  if (!duplicateMode || decisionStarted) return;
  decisionStarted = true;
  if (openAnotherButton) openAnotherButton.disabled = true;
  if (cancelButton) cancelButton.disabled = true;
  try {
    await invoke<boolean>("cancel_duplicate_launch");
  } catch {
    await getCurrentWindow().close();
  }
}

openAnotherButton?.addEventListener("click", () => void openAnother());
cancelButton?.addEventListener("click", () => void cancelDuplicateLaunch());

window.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && duplicateMode) {
    event.preventDefault();
    void cancelDuplicateLaunch();
  }
});

async function initializeLaunchView(): Promise<void> {
  try {
    if (await invoke<boolean>("duplicate_launch_waiting")) {
      showDuplicatePrompt();
    }
  } catch {
    await getCurrentWindow().close();
  }
}

void initializeLaunchView();
