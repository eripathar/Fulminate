(function () {
  "use strict";

  var tauri = window.__TAURI_INTERNALS__;
  var label = tauri && tauri.metadata && tauri.metadata.currentWindow
    ? tauri.metadata.currentWindow.label
    : "mcp-approval";

  function invokeWindow(command) {
    if (!tauri || typeof tauri.invoke !== "function") return;
    tauri.invoke("plugin:window|" + command, { label: label }).catch(function () {});
  }

  function invokeApproval(command, payload) {
    if (!tauri || typeof tauri.invoke !== "function") return;
    tauri.invoke(command, payload || {}).catch(function () {});
  }

  document.addEventListener("mousedown", function (event) {
    if (event.button !== 0 || !event.target.closest("[data-approval-drag]")) return;
    if (event.target.closest("button, a, input, textarea, select, [data-no-drag]")) return;
    event.preventDefault();
    invokeWindow("start_dragging");
  });

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-approval-window-action]").forEach(function (element) {
      element.addEventListener("click", function () {
        invokeWindow(element.getAttribute("data-approval-window-action"));
      });
    });
    document.querySelectorAll("[data-approval-dismiss]").forEach(function (element) {
      element.addEventListener("click", function () {
        invokeApproval("dismiss_mcp_approval_overlay");
      });
    });
    invokeApproval("log_mcp_approval_diagnostic", { event: "shell-ready", detail: "static-shell" });
  });

  window.addEventListener("error", function (event) {
    invokeApproval("log_mcp_approval_diagnostic", { event: "window-error", detail: event.error && event.error.name ? event.error.name : "error" });
  });
  window.addEventListener("unhandledrejection", function () {
    invokeApproval("log_mcp_approval_diagnostic", { event: "unhandled-rejection", detail: "promise" });
  });
})();
