import type { ChangeEventHandler, ReactNode } from "react";

export type PageHeaderFilter = {
  label: string;
  count?: number;
  active?: boolean;
  onClick: () => void;
  className?: string;
};

export type PageHeaderProps = {
  title: string;
  badge?: string;
  count?: number | string;
  onBack?: () => void;
  actions?: ReactNode[];
  subtext?: string;
  search?: { placeholder: string; value: string; onChange: ChangeEventHandler<HTMLInputElement>; disabled?: boolean; unavailableDescription?: string };
  filters?: PageHeaderFilter[];
  rowTwoEnd?: ReactNode;
};

export function PageHeader({ title, badge, count, onBack, actions, subtext, search, filters, rowTwoEnd }: PageHeaderProps) {
  const hasRowTwo = Boolean(search || filters?.length || rowTwoEnd);

  return (
    <header className="page-header">
      <div className="page-header__row-one">
        <div className="page-header__identity">
          {onBack ? <button className="page-header__back" type="button" aria-label="Go back" onClick={onBack}>◂</button> : null}
          <h1 className="page-header__title" title={title}>{title}</h1>
          {badge ? <span className="page-header__badge">{badge}</span> : null}
          {count !== undefined ? <span className="page-header__count">{count}</span> : null}
        </div>
        {actions?.length ? <div className="page-header__actions" role="group" aria-label={`${title} actions`}><div>{actions}</div></div> : null}
      </div>
      {subtext ? <p className="page-header__subtext">{subtext}</p> : null}
      {hasRowTwo ? (
        <div className="page-header__row-two">
          {search ? <div className="page-header__search"><input aria-label={search.placeholder} placeholder={search.placeholder} value={search.value} onChange={search.onChange} disabled={search.disabled} aria-describedby={search.unavailableDescription ? "page-header-search-unavailable" : undefined} />{search.unavailableDescription ? <span id="page-header-search-unavailable" className="page-header__visually-hidden">{search.unavailableDescription}</span> : null}</div> : null}
          {filters?.length ? <div className="page-header__filters" aria-label={`${title} filters`}>{filters.map((filter) => <button key={filter.label} className={`page-header__filter${filter.active ? " page-header__filter--active" : ""}${filter.className ? ` ${filter.className}` : ""}`} type="button" onClick={filter.onClick}>{filter.label}{filter.count !== undefined ? <strong>{filter.count}</strong> : null}</button>)}</div> : null}
          {rowTwoEnd ? <div className="page-header__row-two-end">{rowTwoEnd}</div> : null}
        </div>
      ) : null}
    </header>
  );
}
