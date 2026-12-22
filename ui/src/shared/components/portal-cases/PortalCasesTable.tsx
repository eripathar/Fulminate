import { Fragment, type ReactNode } from "react";

export type PortalCaseColumn<Row> = {
  key: string;
  header: ReactNode;
  render: (row: Row) => ReactNode;
  headerClassName?: string;
  headerAlignment?: "start" | "center";
  cellClassName?: string | ((row: Row) => string | undefined);
  ariaSort?: "ascending" | "descending" | "none";
};

type PortalCasesTableProps<Row> = {
  rows: Row[];
  columns: PortalCaseColumn<Row>[];
  rowKey: (row: Row) => string;
  rowClassName?: (row: Row) => string | undefined;
  onRowActivate?: (row: Row) => void;
  renderLeadingHeader?: () => ReactNode;
  renderLeadingCell?: (row: Row) => ReactNode;
  leadingColumnLabel?: string;
  renderActionHeader?: () => ReactNode;
  renderActionCell?: (row: Row) => ReactNode;
  isExpanded?: (row: Row) => boolean;
  renderDetailRow?: (row: Row) => ReactNode;
  wrapperClassName?: string;
  tableClassName?: string;
};

export function PortalCasesTable<Row>({
  rows, columns, rowKey, rowClassName, onRowActivate, renderLeadingHeader, renderLeadingCell,
  leadingColumnLabel, renderActionHeader, renderActionCell, isExpanded, renderDetailRow,
  wrapperClassName, tableClassName,
}: PortalCasesTableProps<Row>) {
  const hasLeading = Boolean(renderLeadingHeader && renderLeadingCell);
  const hasAction = Boolean(renderActionHeader && renderActionCell);
  const hasDetails = Boolean(isExpanded && renderDetailRow);
  const colSpan = columns.length + Number(hasLeading) + Number(hasAction);
  const activate = (row: Row) => onRowActivate?.(row);

  return <div className={`portal-cases-table-wrap${wrapperClassName ? ` ${wrapperClassName}` : ""}`} tabIndex={0}>
    <table className={`portal-cases-table${tableClassName ? ` ${tableClassName}` : ""}`}>
      <thead><tr>
        {hasLeading ? <th className="portal-cases-table__leading" scope="col" aria-label={leadingColumnLabel || "Row control"}>{renderLeadingHeader!()}</th> : null}
        {columns.map((column) => <th key={column.key} className={[column.headerClassName, column.headerAlignment === "center" ? "portal-cases-table__header--center" : ""].filter(Boolean).join(" ")} scope="col" aria-sort={column.ariaSort}>{column.header}</th>)}
        {hasAction ? <th className="portal-cases-table__action" scope="col">{renderActionHeader!()}</th> : null}
      </tr></thead>
      <tbody>{rows.map((row) => {
        const key = rowKey(row);
        return <Fragment key={key}>
          <tr
            className={rowClassName?.(row)}
            onClick={onRowActivate ? () => activate(row) : undefined}
            onKeyDown={onRowActivate ? (event) => {
              if (event.key === "Enter" || event.key === " ") { event.preventDefault(); activate(row); }
            } : undefined}
            tabIndex={onRowActivate ? 0 : undefined}
          >
            {hasLeading ? <td className="portal-cases-table__leading">{renderLeadingCell!(row)}</td> : null}
            {columns.map((column) => <td key={column.key} className={typeof column.cellClassName === "function" ? column.cellClassName(row) : column.cellClassName}>{column.render(row)}</td>)}
            {hasAction ? <td className="portal-cases-table__action">{renderActionCell!(row)}</td> : null}
          </tr>
          {hasDetails && isExpanded!(row) ? <tr className="portal-cases-table__details" key={`${key}:details`}><td colSpan={colSpan}>{renderDetailRow!(row)}</td></tr> : null}
        </Fragment>;
      })}</tbody>
    </table>
  </div>;
}
