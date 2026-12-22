import { lazy, useEffect, useLayoutEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PropsWithChildren, type ReactNode } from "react";
import { Menu } from "lucide-react";
import { Sidebar, type SidebarRouteKey } from "./Sidebar";
import { GoldDustBackdrop } from "../../shared/components/GoldDustBackdrop";
import { Topbar } from "./Topbar";
import { WorkspaceIcon } from "./WorkspaceIcon";
import type { AppStatusEvent } from "../status/AppStatusContext";
import { LazyFeatureBoundary } from "../../shared/components/LazyFeatureBoundary";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { isTauri } from "../../lib/native";
import { useTheme } from "../theme/ThemeProvider";
const UtilitiesModal = lazy(() => import("../../features/utilities/UtilitiesModal").then((module) => ({ default: module.UtilitiesModal })));
const DashboardHelp = lazy(() => import("../../features/dashboardHelp/DashboardHelp"));
type AppShellProps = PropsWithChildren<{
  variant: "landing" | "workspace";
  topbar?: ReactNode;
  activeSidebarRoute?: SidebarRouteKey;
  onSidebarNavigate?: (route: SidebarRouteKey) => void;
  disabledSidebarRoutes?: SidebarRouteKey[];
  hiddenSidebarRoutes?: SidebarRouteKey[];
  moduleLabel?: "G" | "IT";
  onModuleToggle?: () => void;
  onSettingsClick?: () => void;
  onMinimizeToTray?: () => void;
  onSearchTpClick?: () => void;
  onFilingStatusClick?: (event: ReactMouseEvent<HTMLAnchorElement>) => void;
  onLogout?: () => void;
  mainClassName?: string;
  statusEvent?: AppStatusEvent | null;
  backgroundDownloadCount?: number;
  mobileDrawerOpen?: boolean;
  onMobileDrawerChange?: (open: boolean) => void;
  dashboardHelpAvailable?: boolean;
}>;

export function AppShell({
  variant,
  children,
  topbar,
  activeSidebarRoute,
  onSidebarNavigate,
  disabledSidebarRoutes,
  hiddenSidebarRoutes,
  moduleLabel,
  onModuleToggle,
  onSettingsClick,
  onMinimizeToTray,
  onSearchTpClick,
  onFilingStatusClick,
  onLogout,
  mainClassName,
  statusEvent,
  backgroundDownloadCount = 0,
  mobileDrawerOpen = false,
  onMobileDrawerChange,
  dashboardHelpAvailable = false,
}: AppShellProps) {
  const { resolvedTheme, toggleResolvedTheme } = useTheme();
  const workspaceFrameRef = useRef<HTMLDivElement | null>(null);
  const workspaceTopbarRef = useRef<HTMLDivElement | null>(null);
  const filingScrollTop = useRef(0);
  const [filingHeaderHidden, setFilingHeaderHidden] = useState(false);
  const isFilingStatus = mainClassName === "landing-main--filing-status";
  const [utilitiesOpen, setUtilitiesOpen] = useState(false);
  const [dashboardHelpOpen, setDashboardHelpOpen] = useState(false);
  const utilitiesReturnFocusRef = useRef<HTMLElement | null>(null);
  const mobileDrawerTriggerRef = useRef<HTMLButtonElement | null>(null);
  const wasMobileDrawerOpenRef = useRef(false);
  const mobileDrawerRef = useModalAccessibility<HTMLDivElement>({
    onClose: () => onMobileDrawerChange?.(false),
    enabled: variant === "workspace" && Boolean(mobileDrawerOpen),
  });
  const openUtilities = (event: ReactMouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    utilitiesReturnFocusRef.current = event.currentTarget;
    setUtilitiesOpen(true);
  };
  const closeUtilities = () => {
    setUtilitiesOpen(false);
    window.setTimeout(() => utilitiesReturnFocusRef.current?.focus(), 0);
  };
  const closeDashboardHelp = () => setDashboardHelpOpen(false);
  useEffect(() => {
    if (variant !== "workspace") setDashboardHelpOpen(false);
  }, [variant]);
  useEffect(() => {
    if (isFilingStatus) return;
    filingScrollTop.current = 0;
    setFilingHeaderHidden(false);
  }, [isFilingStatus]);
  useEffect(() => {
    const wasOpen = wasMobileDrawerOpenRef.current;
    wasMobileDrawerOpenRef.current = Boolean(mobileDrawerOpen);
    if (!mobileDrawerOpen && wasOpen) {
      mobileDrawerTriggerRef.current?.focus();
    }
  }, [mobileDrawerOpen]);

  useLayoutEffect(() => {
    if (variant !== "workspace") {
      return;
    }

    const frame = workspaceFrameRef.current;
    const topbarNode = workspaceTopbarRef.current;
    if (!frame || !topbarNode) {
      return;
    }

    const updateTopbarHeight = () => {
      frame.style.setProperty("--workspace-topbar-height", `${Math.ceil(topbarNode.getBoundingClientRect().height)}px`);
    };

    updateTopbarHeight();

    const resizeObserver = typeof ResizeObserver !== "undefined" ? new ResizeObserver(updateTopbarHeight) : null;
    resizeObserver?.observe(topbarNode);
    window.addEventListener("resize", updateTopbarHeight);

    return () => {
      resizeObserver?.disconnect();
      window.removeEventListener("resize", updateTopbarHeight);
    };
  }, [topbar, variant]);

  if (variant === "workspace") {
    return (
      <div className="app-shell app-shell--workspace">
        <Sidebar
          activeRoute={activeSidebarRoute}
          onNavigate={onSidebarNavigate}
          disabledRoutes={disabledSidebarRoutes}
          hiddenRoutes={hiddenSidebarRoutes}
          moduleLabel={moduleLabel}
          onModuleToggle={onModuleToggle}
          onLogout={onLogout}
          onHelp={dashboardHelpAvailable ? () => setDashboardHelpOpen(true) : undefined}
        />
        {mobileDrawerOpen ? (
          <div
            ref={mobileDrawerRef}
            className="workspace-mobile-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Workspace navigation"
            tabIndex={-1}
          >
            <button className="workspace-mobile-drawer__backdrop" type="button" aria-label="Close navigation drawer" onClick={() => onMobileDrawerChange?.(false)} />
            <Sidebar
              activeRoute={activeSidebarRoute}
              onNavigate={(route) => {
                onSidebarNavigate?.(route);
                onMobileDrawerChange?.(false);
              }}
              disabledRoutes={disabledSidebarRoutes}
              hiddenRoutes={hiddenSidebarRoutes}
              moduleLabel={moduleLabel}
              onModuleToggle={onModuleToggle}
              onLogout={onLogout}
              onHelp={dashboardHelpAvailable ? () => {
                onMobileDrawerChange?.(false);
                setDashboardHelpOpen(true);
              } : undefined}
              className="workspace-sidebar--mobile"
            />
          </div>
        ) : null}
        <div className="workspace-frame" ref={workspaceFrameRef}>
          <div className="workspace-topbar-shell" ref={workspaceTopbarRef}>
            {topbar ?? <Topbar />}
          </div>
          <main className={mainClassName ? `workspace-main ${mainClassName}` : "workspace-main"}>
            <div className="workspace-main__content">
              <GoldDustBackdrop className="gold-dust--workspace" />
              {children}
            </div>
          </main>
          <footer className="landing-footer">
            <button
              ref={mobileDrawerTriggerRef}
              className="workspace-mobile-menu-button"
              type="button"
              aria-label="Open workspace navigation"
              aria-expanded={mobileDrawerOpen}
              onClick={() => onMobileDrawerChange?.(!mobileDrawerOpen)}
            >
              <Menu size={17} />
            </button>
            <span className="landing-footer__meta landing-footer__meta--status" aria-live="polite" title={statusEvent?.message ?? "Ready."}>
              {statusEvent?.message ?? "Ready."}
            </span>
            {backgroundDownloadCount > 0 ? (
              <span className="landing-footer__meta landing-footer__meta--status" aria-live="polite">
                {backgroundDownloadCount} BG tasks running
              </span>
            ) : null}
            <nav className="landing-footer__links" aria-label="Footer links">
              <a href="#/select-client" onClick={onSearchTpClick}>Search_TP</a>
              <a href="#/filing-status" onClick={onFilingStatusClick}>Filing status</a>
              <a href="#/dashboard" onClick={openUtilities}>Utilities</a>
            </nav>
          </footer>
          {utilitiesOpen ? <LazyFeatureBoundary label="Utilities" onClose={closeUtilities}><UtilitiesModal onClose={closeUtilities} /></LazyFeatureBoundary> : null}
          {dashboardHelpOpen ? (
            <LazyFeatureBoundary label="Dashboard help" onClose={closeDashboardHelp}>
              <DashboardHelp onClose={closeDashboardHelp} onOverview={() => onSidebarNavigate?.("dashboard")} />
            </LazyFeatureBoundary>
          ) : null}
        </div>
      </div>
    );
  }

  return (
    <div className={`app-shell app-shell--landing${isFilingStatus ? " app-shell--filing-status" : ""}`} onScroll={isFilingStatus ? (event) => {
      const next = event.currentTarget.scrollTop;
      const delta = next - filingScrollTop.current;
      if (next > 0 && Math.abs(delta) < 8) return;
      filingScrollTop.current = next;
      setFilingHeaderHidden(next > 64 && delta > 0);
    } : undefined}>
      <header className="landing-topbar" data-scroll-hidden={isFilingStatus ? filingHeaderHidden : undefined}>
        <div className="landing-topbar__brand">Fulminate</div>
        {isFilingStatus ? <div id="filing-status-mobile-heading" /> : null}
        <div className="landing-topbar__actions">
          {isTauri() && onMinimizeToTray ? (
            <button
              className="icon-button"
              type="button"
              aria-label="Minimize Fulminate to system tray"
              title="Minimize to tray"
              onClick={onMinimizeToTray}
            >
              <WorkspaceIcon name="minimize_to_tray" />
            </button>
          ) : null}
          <button
            className="icon-button"
            type="button"
            aria-label={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} theme`}
          onClick={() => void toggleResolvedTheme()}
          >
            <WorkspaceIcon name={resolvedTheme === "dark" ? "light_mode" : "dark_mode"} />
          </button>
          <button className="icon-button" type="button" aria-label="Global settings" onClick={onSettingsClick}>
            <WorkspaceIcon name="settings" />
          </button>
        </div>
      </header>

      <main className={mainClassName ? `landing-main ${mainClassName}` : "landing-main"}>{children}</main>

      <footer className="landing-footer">
        <span className="landing-footer__meta">(c) 2063</span>
        <nav className="landing-footer__links" aria-label="Footer links">
          <a href="#/select-client" onClick={onSearchTpClick}>Search_TP</a>
          <a href="#/filing-status" onClick={onFilingStatusClick}>Filing status</a>
          <a href="#/dashboard" onClick={openUtilities}>Utilities</a>
        </nav>
      </footer>
      {utilitiesOpen ? <LazyFeatureBoundary label="Utilities" onClose={closeUtilities}><UtilitiesModal onClose={closeUtilities} /></LazyFeatureBoundary> : null}
    </div>
  );
}
