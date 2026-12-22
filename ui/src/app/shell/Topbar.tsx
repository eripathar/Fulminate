import { useEffect, useRef, useState, type ReactNode } from "react";
import { Calendars, Zap } from "lucide-react";
import { WorkspaceIcon } from "./WorkspaceIcon";
import type { PortalStatus } from "../../features/clients/records";
import type { BrowserMode } from "../settings/records";
import { isTauri } from "../../lib/native";
import { useTheme } from "../theme/ThemeProvider";

type TopbarProps = {
  clientName?: string;
  clientMeta?: string;
  connectionLabel?: string;
  portalBusy?: boolean;
  periodSwitcher?: ReactNode;
  onClientNameClick?: () => void;
  onEditClientClick?: () => void;
  portalStatus?: PortalStatus | null;
  onPortalClick?: () => void;
  onSettingsClick?: () => void;
  onNoticesDashboardClick?: () => void;
  onCommandPaletteClick?: () => void;
  onMinimizeToTray?: () => void;
  browserMode?: BrowserMode | null;
  portalLabel?: string;
};

type PortalChipTone = "neutral" | "success" | "danger" | "pending";

function getPortalChipState({
  connectionLabel,
  portalBusy,
  portalStatus,
}: {
  connectionLabel: string;
  portalBusy: boolean;
  portalStatus?: PortalStatus | null;
}): { tone: PortalChipTone; statusLabel: string } {
  const normalizedLabel = connectionLabel.trim().toLowerCase();

  if (portalBusy || normalizedLabel === "connecting...") {
    return { tone: "pending", statusLabel: "Logging in" };
  }
  if (normalizedLabel === "connection failed") {
    return { tone: "danger", statusLabel: "Login failed" };
  }
  if (portalStatus?.state === "logged_in" || normalizedLabel === "connected") {
    return { tone: "success", statusLabel: "Logged in" };
  }
  return { tone: "neutral", statusLabel: "Not connected" };
}

export function Topbar({
  clientName = "No client selected",
  clientMeta = "Choose a client to continue",
  connectionLabel = "Not connected",
  portalBusy = false,
  periodSwitcher,
  onClientNameClick,
  onEditClientClick,
  portalStatus,
  onPortalClick,
  onSettingsClick,
  onNoticesDashboardClick,
  onCommandPaletteClick,
  onMinimizeToTray,
  browserMode,
  portalLabel = "GST Portal",
}: TopbarProps) {
  const { resolvedTheme, toggleResolvedTheme } = useTheme();
  const [compact, setCompact] = useState(() => window.matchMedia("(max-width: 75rem)").matches);
  const [mobilePeriodOpen, setMobilePeriodOpen] = useState(false);
  const mobilePeriodButtonRef = useRef<HTMLButtonElement | null>(null);
  const mobilePeriodPopoverRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const query = window.matchMedia("(max-width: 75rem)");
    const update = () => setCompact(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    if (!mobilePeriodOpen) return;
    const dismissOnOutsideClick = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!mobilePeriodButtonRef.current?.contains(target) && !mobilePeriodPopoverRef.current?.contains(target)) setMobilePeriodOpen(false);
    };
    const dismissOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobilePeriodOpen(false);
    };
    const dismissOnScroll = () => setMobilePeriodOpen(false);
    document.addEventListener("pointerdown", dismissOnOutsideClick);
    document.addEventListener("keydown", dismissOnEscape);
    window.addEventListener("scroll", dismissOnScroll, true);
    return () => {
      document.removeEventListener("pointerdown", dismissOnOutsideClick);
      document.removeEventListener("keydown", dismissOnEscape);
      window.removeEventListener("scroll", dismissOnScroll, true);
    };
  }, [mobilePeriodOpen]);
  useEffect(() => {
    const closeMobilePeriod = () => setMobilePeriodOpen(false);
    window.addEventListener("fulminate:period-range-applied", closeMobilePeriod);
    return () => window.removeEventListener("fulminate:period-range-applied", closeMobilePeriod);
  }, []);
  const { tone, statusLabel } = getPortalChipState({ connectionLabel, portalBusy, portalStatus });
  const titleContent = (
    <span className="workspace-topbar__title-copy">
      <span title={clientName}>{clientName}</span>
      <span className="workspace-topbar__meta" title={clientMeta}>
        <span className="u-mono-code u-allow-select">{clientMeta}</span>
      </span>
    </span>
  );

  return (
    <>
    <header className={compact ? "workspace-topbar workspace-topbar--compact" : "workspace-topbar"}>
      {compact ? (
        <>
          <div className="workspace-topbar__mobile-title">
            {onClientNameClick ? <button className="workspace-topbar__title-button" type="button" onClick={onClientNameClick} aria-label="Back to client selection"><WorkspaceIcon name="chevron_left" className="workspace-topbar__back-icon" strokeWidth={3} /><span title={clientName}>{clientName}</span></button> : <span title={clientName}>{clientName}</span>}
          </div>
          <span className="workspace-topbar__mobile-meta u-mono-code u-allow-select" title={clientMeta}>{clientMeta}</span>
        </>
      ) : <div className="workspace-topbar__leading">
        <div className="workspace-topbar__title">
          {onClientNameClick ? (
            <button
              className="workspace-topbar__title-button"
              type="button"
              onClick={onClientNameClick}
              aria-label="Back to client selection"
            >
              <WorkspaceIcon name="chevron_left" className="workspace-topbar__back-icon" strokeWidth={3} />
              {titleContent}
            </button>
          ) : (
            titleContent
          )}
          {onEditClientClick && !compact ? (
            <button
              className="icon-button icon-button--workspace workspace-topbar__edit-client-button"
              type="button"
              onClick={onEditClientClick}
              aria-label={`Edit ${clientName}`}
              title="Edit client"
            >
              <WorkspaceIcon name="edit" />
            </button>
          ) : null}
        </div>
      </div>}

      <div className="workspace-topbar__actions">
        {compact ? <button ref={mobilePeriodButtonRef} className="icon-button icon-button--workspace" type="button" aria-label="Change period" aria-expanded={mobilePeriodOpen} onClick={() => setMobilePeriodOpen((open) => !open)}><Calendars aria-hidden="true" size={18} /></button> : null}
        <button
          className={`workspace-portal-chip workspace-portal-chip--${tone}`}
          type="button"
          onClick={onPortalClick}
          aria-label={`${portalLabel} status: ${statusLabel}`}
          aria-busy={portalBusy}
          disabled={portalBusy}
        >
          <span
            className={`workspace-portal-chip__dot workspace-portal-chip__dot--${tone}${portalBusy ? " workspace-portal-chip__dot--pulse" : ""}`}
          />
          <span className="workspace-portal-chip__stack">
            <span className="workspace-portal-chip__label">{portalLabel}</span>
            <span className={`workspace-portal-chip__status workspace-portal-chip__status--${tone}`}>{statusLabel}</span>
          </span>
        </button>
        {!compact && browserMode != null && (
          <span
            className={`workspace-browser-mode-pill workspace-browser-mode-pill--${browserMode === "headed_automated" ? "auto" : "manual"}`}
            title={browserMode === "headed_automated" ? `${portalLabel} will be connected automatically when needed` : "Manual Browser"}
            role="img"
            aria-label={browserMode === "headed_automated" ? `${portalLabel} connects automatically when needed` : "Manual Browser"}
          >
            {browserMode === "headed_automated" ? <Zap aria-hidden="true" size={16} strokeWidth={2.5} /> : "Manual"}
          </span>
        )}
        {!compact ? periodSwitcher : null}
        {!compact ? <div id="workspace-topbar-period-slot" className="workspace-topbar__period-slot" /> : null}
        {isTauri() && onMinimizeToTray ? (
          <button
            className="icon-button icon-button--workspace workspace-topbar__tray-button"
            type="button"
            onClick={onMinimizeToTray}
            aria-label="Minimize Fulminate to system tray"
            title="Minimize to tray"
          >
            <WorkspaceIcon name="minimize_to_tray" />
          </button>
        ) : null}
        {onNoticesDashboardClick ? (
          <button className="icon-button icon-button--workspace" type="button" aria-label="Notices dashboard" title="Notices dashboard" onClick={onNoticesDashboardClick}>
            <WorkspaceIcon name="globe" />
          </button>
        ) : null}
        <button className="icon-button icon-button--workspace" type="button" aria-label="Open command palette" onClick={onCommandPaletteClick}>
          <WorkspaceIcon name="search" />
        </button>
        {!compact ? <button
          className="icon-button icon-button--workspace"
          type="button"
          aria-label="Notifications"
          onClick={() => window.dispatchEvent(new Event("fulminate:activity-notifications"))}
        >
          <WorkspaceIcon name="notifications" />
        </button> : null}
        <button
          className="icon-button icon-button--workspace"
          type="button"
          aria-label={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} theme`}
          onClick={() => void toggleResolvedTheme()}
        >
          <WorkspaceIcon name={resolvedTheme === "dark" ? "light_mode" : "dark_mode"} />
        </button>
        <button
          className="icon-button icon-button--workspace workspace-topbar__settings-button"
          type="button"
          aria-label="Global settings"
          onClick={onSettingsClick}
        >
          <WorkspaceIcon name="settings" />
        </button>
      </div>
    </header>
    {compact && mobilePeriodOpen ? <div ref={mobilePeriodPopoverRef} className="workspace-mobile-period-popover">{periodSwitcher}</div> : null}
    </>
  );
}
