import { WorkspaceIcon, type WorkspaceIconName } from "../../../app/shell/WorkspaceIcon";
import { IncomeTaxRunCard } from "./IncomeTaxRunCard";

type IncomeTaxDashboardPageProps = {
  loginId: string;
  assessmentYear: string;
  postStatus: (category: "LOGIN_STATUS" | "GENERAL_ERROR", message: string) => void;
  onEnsureLogin: () => Promise<string>;
};

const comingSoonTools = [
  {
    title: "ITR",
    icon: "description",
  },
  {
    title: "Demands",
    icon: "notifications",
  },
  {
    title: "Challans",
    icon: "account_balance_wallet",
  },
] satisfies ReadonlyArray<{ title: string; icon: WorkspaceIconName }>;

function IncomeTaxComingSoonPanel({ title, icon }: { title: string; icon: WorkspaceIconName }) {
  return (
    <section className="glass-panel ui-panel dashboard-panel dashboard-panel--compact">
      <div className="glass-panel__shine" />
      <div className="dashboard-panel__header ui-section-header">
        <h2 className="dashboard-panel__title">
          <WorkspaceIcon name={icon} />
          <span>{title}</span>
        </h2>
      </div>
      <div className="dashboard-launcher-list">
        <button className="dashboard-launcher-card dashboard-launcher-card--inactive" type="button" disabled>
          <span className="dashboard-launcher-card__label">Coming soon</span>
        </button>
      </div>
    </section>
  );
}

export function IncomeTaxDashboardPage({
  loginId,
  assessmentYear,
  postStatus,
  onEnsureLogin,
}: IncomeTaxDashboardPageProps) {
  return (
    <section className="dashboard-page income-tax-dashboard-page" data-testid="income-tax-dashboard-page">
      <div className="dashboard-home-grid ui-auto-grid ui-auto-grid--dashboard">
        <IncomeTaxRunCard
          loginId={loginId}
          assessmentYear={assessmentYear}
          postStatus={postStatus}
          onEnsureLogin={onEnsureLogin}
        />
        {comingSoonTools.map((tool) => (
          <IncomeTaxComingSoonPanel key={tool.title} title={tool.title} icon={tool.icon} />
        ))}
      </div>
    </section>
  );
}
