import { WorkspaceIcon, type WorkspaceIconName } from "./WorkspaceIcon";
import { useModuleRegistry } from "../modules/useModuleRegistry";
import { isScopedRemote } from "../../api/runtimeMode";

export type SidebarRouteKey = "dashboard" | "downloads" | "reconciliation" | "notices" | "inventory" | "automations";

const navItems: Array<{ icon: WorkspaceIconName; route: SidebarRouteKey; label: string; interactive: boolean }> = [
  { icon: "dashboard", route: "dashboard", label: "Overview", interactive: true },
  { icon: "download", route: "downloads", label: "Downloads", interactive: true },
  { icon: "swap_horiz", route: "reconciliation", label: "Reconciliation", interactive: false },
  { icon: "description", route: "notices", label: "Notices", interactive: true },
  { icon: "list_checks", route: "inventory", label: "Inventory", interactive: false },
  { icon: "calendar_sync", route: "automations", label: "Schedules", interactive: true },
];

type SidebarProps = {
  activeRoute?: SidebarRouteKey;
  onNavigate?: (route: SidebarRouteKey) => void;
  moduleLabel?: "G" | "IT";
  onModuleToggle?: () => void;
  disabledRoutes?: SidebarRouteKey[];
  hiddenRoutes?: SidebarRouteKey[];
  onLogout?: () => void;
  onHelp?: () => void;
  className?: string;
};

export function Sidebar({
  activeRoute = "dashboard",
  onNavigate,
  moduleLabel = "G",
  onModuleToggle,
  disabledRoutes = [],
  hiddenRoutes = [],
  onLogout,
  onHelp,
  className,
}: SidebarProps) {
  const { hasModule } = useModuleRegistry();
  const effectiveHiddenRoutes = new Set(hiddenRoutes);
  if (!hasModule("notices-basic")) effectiveHiddenRoutes.add("notices");
  if (isScopedRemote()) { effectiveHiddenRoutes.add("notices"); effectiveHiddenRoutes.add("automations"); }

  return (
    <aside className={className ? `workspace-sidebar ${className}` : "workspace-sidebar"}>
      <button
        className="workspace-sidebar__brand"
        type="button"
        onClick={onModuleToggle}
        disabled={isScopedRemote()}
        aria-label={`Switch from ${moduleLabel === "G" ? "GST" : "Income Tax"} module`}
      >
        {moduleLabel}
      </button>

      <nav className="workspace-sidebar__nav" aria-label="Primary">
        {navItems.filter((item) => !effectiveHiddenRoutes.has(item.route)).map((item) => {
          const disabled = !item.interactive || disabledRoutes.includes(item.route);
          return (
            <button
              key={item.route}
              className={item.route === activeRoute ? "sidebar-icon sidebar-icon--active" : "sidebar-icon"}
              type="button"
              aria-label={item.label}
              aria-current={item.route === activeRoute ? "page" : undefined}
              aria-disabled={disabled ? "true" : undefined}
              disabled={disabled}
              onClick={!disabled ? () => onNavigate?.(item.route) : undefined}
            >
              <WorkspaceIcon name={item.icon} />
            </button>
          );
        })}
      </nav>

      <div className="workspace-sidebar__footer">
        <button className="sidebar-icon" type="button" aria-label="Help" disabled={!onHelp} onClick={onHelp}>
          <WorkspaceIcon name="help" />
        </button>
        <button className="sidebar-icon" type="button" aria-label="Logout" onClick={onLogout}>
          <WorkspaceIcon name="logout" />
        </button>
      </div>
    </aside>
  );
}
