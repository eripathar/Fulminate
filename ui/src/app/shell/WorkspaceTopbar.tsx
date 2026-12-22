import type { BrowserMode } from "../settings/records";
import type { PortalStatus, SelectedClient } from "../../features/clients/records";
import { formatClientIdentityLabel } from "../../features/clients/clientIdentityLabel";
import type { FY } from "../../shared/hooks/useDateFilter";
import { PeriodSwitcher } from "./PeriodSwitcher";
import { Topbar } from "./Topbar";

type WorkspaceTopbarProps = {
  selectedClient: SelectedClient;
  portalBusy: boolean;
  portalStatus: PortalStatus | null;
  browserMode: BrowserMode | null;
  fromMonth: string;
  toMonth: string;
  maxMonth: string;
  fyOptions: FY[];
  onRangeChange: (fromMonth: string, toMonth: string) => void;
  onPortalClick: () => void;
  onCommandPaletteClick: () => void;
  onMinimizeToTray: () => void;
  onSettingsClick: () => void;
  onNoticesDashboardClick?: () => void;
  onClientNameClick: () => void;
  onEditClientClick: () => void;
  module?: "gst" | "income-tax";
  assessmentYear?: string;
  onAssessmentYearChange?: (assessmentYear: string) => void;
};

export function WorkspaceTopbar({
  selectedClient,
  portalBusy,
  portalStatus,
  browserMode,
  fromMonth,
  toMonth,
  maxMonth,
  fyOptions,
  onRangeChange,
  onPortalClick,
  onCommandPaletteClick,
  onMinimizeToTray,
  onSettingsClick,
  onNoticesDashboardClick,
  onClientNameClick,
  onEditClientClick,
  module = "gst",
  assessmentYear = "2025-26",
  onAssessmentYearChange,
}: WorkspaceTopbarProps) {
  const isIncomeTax = module === "income-tax";
  return (
    <Topbar
      clientName={selectedClient.name || selectedClient.username}
      clientMeta={formatClientIdentityLabel(selectedClient, isIncomeTax ? "income-tax" : "gst")}
      connectionLabel={selectedClient.connectionLabel}
      portalBusy={portalBusy}
      portalStatus={portalStatus}
      browserMode={browserMode}
      onPortalClick={onPortalClick}
      onCommandPaletteClick={onCommandPaletteClick}
      onMinimizeToTray={onMinimizeToTray}
      onSettingsClick={onSettingsClick}
      onNoticesDashboardClick={onNoticesDashboardClick}
      onClientNameClick={onClientNameClick}
      onEditClientClick={onEditClientClick}
      portalLabel={isIncomeTax ? "IT Portal" : "GST Portal"}
      periodSwitcher={isIncomeTax ? (
        <label className="workspace-ay-selector">
          <span>AY</span>
          <select
            value={assessmentYear}
            onChange={(event) => onAssessmentYearChange?.(event.target.value)}
            aria-label="Assessment year"
          >
            {["2027-28", "2026-27", "2025-26", "2024-25", "2023-24"].map((year) => (
              <option key={year} value={year}>{year}</option>
            ))}
          </select>
        </label>
      ) : (
        <PeriodSwitcher
          fromMonth={fromMonth}
          toMonth={toMonth}
          maxMonth={maxMonth}
          fyOptions={fyOptions}
          onRangeChange={onRangeChange}
        />
      )}
    />
  );
}
