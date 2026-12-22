import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
import "@fontsource/inter/800.css";
import "@fontsource/manrope/400.css";
import "@fontsource/manrope/500.css";
import "@fontsource/manrope/600.css";
import "@fontsource/manrope/700.css";
import "@fontsource/manrope/800.css";
import App from "./App";
import { LazyFeatureBoundary } from "./shared/components/LazyFeatureBoundary";
import { McpApprovalApp } from "./mcpApproval";
import { appQueryClient } from "./app/query/queryClient";
import "./styles/base.css";
import "./styles/tokens.css";
import "./styles/app.css";
import "./styles/client-selection-layout.css";
import "./styles/client-selection-list.css";
import "./styles/client-credentials-modal.css";
import "./styles/client-profile.css";
import "./styles/client-profile-bento.css";
import "./styles/client-segment-picker.css";
import "./styles/modal-entrance.css";
import "./styles/client-selection-responsive.css";
import "./styles/filing-status.css";
import "./styles/filing-status-sync.css";
import "./styles/downloads-queue-modal.css";
import "./styles/downloads-modals.css";
import "./styles/global-settings-browser.css";
import "./styles/global-settings-appearance.css";
import "./styles/global-settings-modal.css";
import "./styles/user-access-settings.css";
import "./styles/global-settings-prewarm.css";
import "./styles/gold-dust.css";
import "./styles/navigation.css";
import "./styles/command-palette.css";
import "./styles/topbar-range-selector.css";
import "./styles/workspace-layout.css";
import "./styles/module-transitions.css";
import "./styles/dashboard-panels.css";
import "./styles/dashboard-launchers.css";
import "./styles/dashboard-status.css";
import "./styles/workspace-responsive.css";
import "./styles/workspace-topbar.css";
import "./styles/workspace-status-footer.css";
import "./styles/wiring.css";
import "./styles/reconciliation.css";
import "./styles/typography.css";
import "./styles/overview-conso.css";
import "./styles/manual-download-banner.css";
import "./styles/manual-download-toast.css";
import "./styles/shared-ui.css";
import "./styles/page-header.css";
import "./styles/startup-gate.css";
import "./styles/welcome-screen.css";
import "./styles/search-tp.css";
import "./styles/chatbot.css";
import "./styles/activity-center.css";
import "./styles/app-notifications.css";
import "./styles/schedules.css";
import "./styles/income-tax-dashboard.css";
import "./styles/theme-tokens.css";
import "./styles/theme-overrides.css";
import "./styles/mcp-approval.css";
import "./styles/mcp-access-settings.css";

const root = document.getElementById("root");

if (!root) {
  throw new Error("Root element #root not found.");
}

createRoot(root).render(
  <StrictMode>
    <LazyFeatureBoundary label="Fulminate" failureMessage="Fulminate could not display this screen. Unsaved entries may be unavailable.">
      <QueryClientProvider client={appQueryClient}>
        {new URLSearchParams(window.location.search).get("window") === "mcp-approval"
          ? <McpApprovalApp />
          : <App />}
      </QueryClientProvider>
    </LazyFeatureBoundary>
  </StrictMode>,
);
