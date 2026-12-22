import { WorkspaceIcon } from "./WorkspaceIcon";

type WorkspacePageHeaderProps = {
  sectionLabel: string;
  subLabel?: string;
  onNavigateBack: () => void;
};

export function WorkspacePageHeader({ sectionLabel, subLabel, onNavigateBack }: WorkspacePageHeaderProps) {
  return (
    <header className="workspace-page-header">
      <button className="ghost-button workspace-page-header__dashboard" type="button" onClick={onNavigateBack}>
        <WorkspaceIcon name="arrow_back" />
        <span>Dashboard</span>
      </button>
      <div className="workspace-page-header__titles">
        <p className="workspace-page-header__label">{sectionLabel}</p>
        {subLabel ? <p className="workspace-page-header__sub-label">{subLabel}</p> : null}
      </div>
    </header>
  );
}
