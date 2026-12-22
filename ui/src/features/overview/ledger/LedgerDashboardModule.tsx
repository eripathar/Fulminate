import { WorkspaceIcon } from "../../../app/shell/WorkspaceIcon";

type LedgerDashboardModuleProps = {
  busy: boolean;
  onLaunch: (kind: "ECL" | "ECRL" | "ECRR") => void;
  onError: (message: string) => void;
  onOpenDrc03: () => void;
};

const ledgerRows = [
  { label: "ECL", kind: "ECL" as const },
  { label: "ECrL", kind: "ECRL" as const },
  { label: "ECRR", kind: "ECRR" as const },
];

// TODO: Resume the interrupted Ledgers module UI split and finish separating its dashboard actions.
export default function LedgerDashboardModule({ busy, onLaunch, onError, onOpenDrc03 }: LedgerDashboardModuleProps) {
  return (
    <section className="glass-panel ui-panel dashboard-panel dashboard-panel--compact">
      <div className="glass-panel__shine" />
      <div className="dashboard-panel__header ui-section-header">
        <h2 className="dashboard-panel__title">
          <WorkspaceIcon name="list_alt" />
          <span>Ledgers &amp; Demands</span>
        </h2>
      </div>
      <div className="dashboard-launcher-list dashboard-launcher-list--reco">
        {ledgerRows.map((ledger) => (
          <button
            key={ledger.label}
            className="dashboard-launcher-card"
            type="button"
            disabled={busy}
            onClick={() => {
              try {
                onLaunch(ledger.kind);
              } catch (error) {
                onError(error instanceof Error ? error.message : `${ledger.label} export failed.`);
              }
            }}
          >
            <span className="dashboard-launcher-card__label">{ledger.label}</span>
          </button>
        ))}
        <button className="dashboard-launcher-card dashboard-launcher-card--inactive" type="button" disabled title="Coming soon">
          <span className="dashboard-launcher-card__label">Challans</span>
        </button>
        <button className="dashboard-launcher-card" type="button" onClick={onOpenDrc03}>
          <span className="dashboard-launcher-card__label">DRC-03 Status</span>
        </button>
        <button className="dashboard-launcher-card dashboard-launcher-card--inactive" type="button" disabled title="Coming soon">
          <span className="dashboard-launcher-card__label">Demands O/s.</span>
        </button>
      </div>
    </section>
  );
}
