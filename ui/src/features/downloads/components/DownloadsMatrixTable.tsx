import { Fragment, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import { MoveHorizontal } from "lucide-react";
import { makeSelectionKey } from "../downloadSelection";
import { openDownloadFile, revealDownloadFile } from "../fileOperations";
import type { DownloadSelectionKey, DownloadsMatrix } from "../records";
import { getFileAccessAction } from "../../../shared/fileAccessGesture";
import { isRemoteBrowser } from "../../../api/runtimeMode";

const PAGE_TWO_PERIOD_COLUMN_WIDTH_PX = 176;
const PAGE_TWO_REPORT_COLUMN_WIDTH_PX = 106;
const PAGE_TWO_MORE_COLUMN_WIDTH_PX = 52;

type DownloadsMatrixTableProps = {
  collapsedFys: Record<string, boolean>;
  matrix: DownloadsMatrix;
  selection: Set<DownloadSelectionKey>;
  hoveredPeriod: string;
  hoveredColumn: string;
  isSelectable: (period: string, columnKey: string) => boolean;
  onToggleAllSelection: () => void;
  onToggleFyExpanded: (fy: string) => void;
  onToggleFySelection: (fy: string) => void;
  onToggleFyColumnSelection: (fy: string, columnKey: string) => void;
  onToggleRowSelection: (period: string) => void;
  onToggleSelection: (period: string, columnKey: string) => void;
  onAddSelection: (keys: ReadonlySet<DownloadSelectionKey>) => void;
  onHoveredPeriodChange: (period: string) => void;
  onHoveredColumnChange: (columnKey: string) => void;
  gstinFolder?: string;
  onNavigatePage: () => void;
  page: number;
};

type CellPosition = { period: string; columnKey: string };

function makeGroupClass(label: string): string {
  return label.replace(/\s+/g, "-").toLowerCase();
}

function fallbackYearColumnSummary(
  year: DownloadsMatrix["financialYears"][number],
  columnKey: string,
): { availableCount: number; totalCount: number; isPartial: boolean } {
  const totalCount = year.rows.length;
  const availableCount = year.rows.reduce(
    (count, row) => count + (row.cells[columnKey]?.state === "available" ? 1 : 0),
    0,
  );
  return {
    availableCount,
    totalCount,
    isPartial: availableCount > 0 && availableCount < totalCount,
  };
}

export function DownloadsMatrixTable({
  collapsedFys,
  matrix,
  selection,
  hoveredPeriod,
  hoveredColumn,
  isSelectable,
  onToggleAllSelection,
  onToggleFyExpanded,
  onToggleFySelection,
  onToggleFyColumnSelection,
  onToggleRowSelection,
  onToggleSelection,
  onAddSelection,
  onHoveredPeriodChange,
  onHoveredColumnChange,
  gstinFolder = "",
  onNavigatePage,
  page,
}: DownloadsMatrixTableProps) {
  const [fileError, setFileError] = useState("");
  const [rangePreview, setRangePreview] = useState<ReadonlySet<DownloadSelectionKey> | null>(null);
  const drag = useRef<{ anchor: CellPosition; pointerId: number; x: number; y: number; end?: CellPosition } | null>(null);
  const suppressClick = useRef(false);
  const totalReportColumns = matrix.groups.reduce((count, group) => count + group.columns.length, 0);
  const isPageTwo = page === 2;
  const pageTwoTableWidth =
    PAGE_TWO_PERIOD_COLUMN_WIDTH_PX + totalReportColumns * PAGE_TWO_REPORT_COLUMN_WIDTH_PX + PAGE_TWO_MORE_COLUMN_WIDTH_PX;
  const tableStyle: CSSProperties = isPageTwo
    ? {
        width: `${pageTwoTableWidth}px`,
        "--downloads-period-column-width": `${PAGE_TWO_PERIOD_COLUMN_WIDTH_PX}px`,
        "--downloads-report-column-width": `${PAGE_TWO_REPORT_COLUMN_WIDTH_PX}px`,
        "--downloads-more-column-width": `${PAGE_TWO_MORE_COLUMN_WIDTH_PX}px`,
      } as CSSProperties
    : { ["--downloads-column-count" as string]: totalReportColumns };
  const orderedColumns = matrix.groups.flatMap(({ groupLabel, columns }) => {
    const groupClass = makeGroupClass(groupLabel);
    return columns.map((column) => ({
      ...column,
      groupClass,
      reportLabel: groupLabel === column.label ? column.label : `${groupLabel} ${column.label}`,
    }));
  });

  const rangeKeys = (anchor: CellPosition, end: CellPosition) => {
    const periods = matrix.financialYears.filter((year) => !collapsedFys[year.fy]).flatMap((year) => year.rows.map((row) => row.period));
    const columns = orderedColumns.map((column) => column.key);
    const firstRow = periods.indexOf(anchor.period);
    const lastRow = periods.indexOf(end.period);
    const firstColumn = columns.indexOf(anchor.columnKey);
    const lastColumn = columns.indexOf(end.columnKey);
    const keys = new Set<DownloadSelectionKey>();
    if (Math.min(firstRow, lastRow, firstColumn, lastColumn) < 0) return keys;
    for (const period of periods.slice(Math.min(firstRow, lastRow), Math.max(firstRow, lastRow) + 1)) {
      for (const columnKey of columns.slice(Math.min(firstColumn, lastColumn), Math.max(firstColumn, lastColumn) + 1)) {
        if (isSelectable(period, columnKey)) keys.add(makeSelectionKey(period, columnKey));
      }
    }
    return keys;
  };

  const moveRange = (event: PointerEvent<HTMLTableElement>) => {
    const gesture = drag.current;
    if (!gesture || gesture.pointerId !== event.pointerId) return;
    if (!gesture.end) {
      if (Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) < 5) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      suppressClick.current = true;
    }
    const cell = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLTableCellElement>("td[data-range-column]");
    const period = cell?.parentElement?.dataset.rangePeriod;
    const columnKey = cell?.dataset.rangeColumn;
    const end = period && columnKey && cell?.closest("table") === event.currentTarget
      ? { period, columnKey }
      : gesture.end ?? gesture.anchor;
    if (gesture.end?.period === end.period && gesture.end.columnKey === end.columnKey) return;
    gesture.end = end;
    setRangePreview(rangeKeys(gesture.anchor, end));
  };

  const cancelRange = () => {
    drag.current = null;
    setRangePreview(null);
  };

  const handleCellClick = (
    event: React.MouseEvent<HTMLButtonElement>,
    period: string,
    columnKey: string,
    cell: DownloadsMatrix["financialYears"][number]["rows"][number]["cells"][string],
  ) => {
    const fileAccessAction = getFileAccessAction(event);

    // A browser cannot reveal a folder on the host. Keep Shift-click from
    // invoking the desktop-only action or surfacing its error.
    if (isRemoteBrowser() && fileAccessAction === "reveal") {
      onToggleSelection(period, columnKey);
      return;
    }

    if (fileAccessAction) {
      const files = cell.meta?.files ?? [];
      if (!files.length) {
        setFileError("This cell does not have an available file to open.");
        event.preventDefault();
        return;
      }

      // A matrix cell represents its first indexed artifact for direct file access.
      const firstFile = files[0];
      const fileIndex = 0;

      if (fileAccessAction === "reveal") {
        // Reveal the folder
        void revealDownloadFile(period, columnKey, fileIndex, gstinFolder, firstFile?.filePath, firstFile?.artifactId).catch((error) => setFileError(error instanceof Error ? error.message : "Could not reveal this file."));
      } else {
        // Open the file
        void openDownloadFile(period, columnKey, fileIndex, gstinFolder, firstFile?.filePath, firstFile?.artifactId).catch((error) => setFileError(error instanceof Error ? error.message : "Could not open this file."));
      }

      event.preventDefault();
      return;
    }

    // Normal click: proceed with selection toggle
    onToggleSelection(period, columnKey);
  };

  return (
    <>
      <p className="downloads-swipe-hint">
        <MoveHorizontal aria-hidden="true" size={18} strokeWidth={2} />
        <span>Swipe matrix horizontally</span>
      </p>
      <p className="downloads-range-hint">Drag across cells to select a range</p>
      <div className="downloads-table-wrap">
        {fileError ? <p role="alert" className="downloads-error-note">{fileError}</p> : null}
        <table
          className={`downloads-table${page === 2 ? " downloads-table--page-2" : ""}${rangePreview ? " downloads-table--selecting-range" : ""}`}
          style={tableStyle}
          onPointerDownCapture={() => { suppressClick.current = false; }}
          onPointerMove={moveRange}
          onPointerLeave={() => { if (!drag.current?.end) cancelRange(); }}
          onPointerUp={(event) => {
            const gesture = drag.current;
            if (gesture?.pointerId !== event.pointerId) return;
            if (gesture.end) onAddSelection(rangeKeys(gesture.anchor, gesture.end));
            cancelRange();
          }}
          onPointerCancel={cancelRange}
          onLostPointerCapture={cancelRange}
          onKeyDown={(event) => {
            if (event.key === "Escape" && drag.current) {
              event.stopPropagation();
              cancelRange();
            }
          }}
          onClickCapture={(event) => {
            if (!suppressClick.current || event.detail === 0) return;
            suppressClick.current = false;
            event.stopPropagation();
            event.preventDefault();
          }}
        >
        <colgroup>
          <col className="downloads-table__col downloads-table__col--period" />
          {orderedColumns.map((column) => (
              <col key={column.key} className="downloads-table__col downloads-table__col--report" />
          ))}
          <col className="downloads-table__col downloads-table__col--more" />
        </colgroup>
        <thead>
          <tr>
            <th rowSpan={2}>
              <button className="downloads-selector downloads-selector--header" type="button" onClick={onToggleAllSelection}>
                <span className="downloads-selector__box" />
                <span>Period</span>
              </button>
            </th>
            {matrix.groups.map((group) => (
              <th key={group.groupLabel} className={`downloads-group downloads-group--${makeGroupClass(group.groupLabel)}`} colSpan={group.columns.length}>
                {group.groupLabel}
              </th>
            ))}
            <th rowSpan={2} className="downloads-applications-link"><button type="button" title={page === 1 ? "Open downloads matrix page 2" : "Return to downloads matrix page 1"} aria-label={page === 1 ? "Open downloads matrix page 2" : "Return to downloads matrix page 1"} onClick={onNavigatePage}>{page === 1 ? ">" : "<"}</button></th>
          </tr>
          <tr>
            {orderedColumns.map((column) => {
              return (
                <th
                  key={column.key}
                  className={`downloads-subhead downloads-subhead--${column.groupClass} ${hoveredColumn === column.key ? "downloads-subhead--hovered" : ""}`}
                  onMouseEnter={() => onHoveredColumnChange(column.key)}
                  onMouseLeave={() => onHoveredColumnChange("")}
                >
                  {column.label}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {matrix.financialYears.map((year) => (
            <Fragment key={year.fy}>
              <tr key={year.fy} className="downloads-fy-row">
                <td>
                  <div className="downloads-fy-row__period">
                    <button
                      type="button"
                      className="downloads-fy-toggle"
                      aria-label={collapsedFys[year.fy] ? `Expand ${year.label}` : `Collapse ${year.label}`}
                      aria-expanded={!collapsedFys[year.fy]}
                      onClick={() => onToggleFyExpanded(year.fy)}
                    >
                      <span className={`downloads-fy-toggle__chevron${collapsedFys[year.fy] ? "" : " downloads-fy-toggle__chevron--expanded"}`}>{">"}</span>
                    </button>
                    <button className="downloads-selector downloads-selector--fy" type="button" onClick={() => onToggleFySelection(year.fy)}>
                      <span className="downloads-selector__box" />
                      <span>{year.label}</span>
                    </button>
                  </div>
                </td>
                {matrix.groups.flatMap((group) =>
                  group.columns.map((column) => {
                    const columnKey = column.key;
                    const groupClass = makeGroupClass(group.groupLabel);
                    const annualCell = year.annualCells?.[columnKey];
                    const yearColumnSummary = year.columnSummaries[columnKey] ?? fallbackYearColumnSummary(year, columnKey);
                    const yearColumnKeys = annualCell ? (isSelectable(year.fy, columnKey) ? [makeSelectionKey(year.fy, columnKey)] : []) : year.rows
                      .filter((row) => isSelectable(row.period, columnKey))
                      .map((row) => makeSelectionKey(row.period, columnKey));
                    const yearColumnSelectable = yearColumnKeys.length > 0;
                    const yearColumnSelected = yearColumnSelectable && yearColumnKeys.every((key) => selection.has(key));
                    const yearColumnAvailable = annualCell ? annualCell.state === "available" :
                      yearColumnSummary.totalCount > 0 && yearColumnSummary.availableCount === yearColumnSummary.totalCount;
                    return (
                      <td
                        key={`${year.fy}:${columnKey}`}
                        className={[
                          "downloads-fy-row__cell",
                          `downloads-cell--group-${groupClass}`,
                        ].join(" ")}
                      >
                        <button
                          aria-label={`${year.label} ${group.groupLabel}: ${annualCell ? `${annualCell.state}, ${annualCell.phase}` : "select year"}`}
                          title={annualCell ? `${annualCell.state}: ${annualCell.phase}` : undefined}
                          aria-pressed={yearColumnSelected}
                          className={[
                            "downloads-year-selector",
                            yearColumnSelectable ? "downloads-year-selector--actionable" : "downloads-year-selector--disabled",
                            yearColumnAvailable ? "downloads-year-selector--available" : "",
                            yearColumnSummary.isPartial ? "downloads-year-selector--partial" : "",
                            yearColumnSelected ? "downloads-year-selector--selected" : "",
                          ].join(" ")}
                          disabled={!yearColumnSelectable}
                          type="button"
                          onClick={() => onToggleFyColumnSelection(year.fy, columnKey)}
                        >
                          <span className="downloads-year-selector__box" />
                        </button>
                      </td>
                    );
                  }),
                )}
                <td className="downloads-applications-link" />
              </tr>
              {!collapsedFys[year.fy]
                ? year.rows.map((row) => (
                <tr
                  key={row.period}
                  data-range-period={row.period}
                  className={hoveredPeriod === row.period ? "downloads-month-row downloads-month-row--hovered" : "downloads-month-row"}
                  onMouseEnter={() => onHoveredPeriodChange(row.period)}
                  onMouseLeave={() => onHoveredPeriodChange("")}
                >
                  <td>
                    <button className="downloads-selector downloads-selector--month" type="button" onClick={() => onToggleRowSelection(row.period)}>
                      <span className="downloads-selector__box" />
                      <span>{row.label}</span>
                    </button>
                  </td>
                  {orderedColumns.map((column) => {
                    const columnKey = column.key;
                    const cell = row.cells[columnKey];
                    if (!cell) return <td key={`${row.period}:${columnKey}`} data-range-column={columnKey} className="downloads-cell downloads-cell--disabled"><button className="downloads-cell__button" type="button" disabled aria-label="Not applicable"><span className="downloads-cell__checkbox" /></button></td>;
                    const selectionKey = makeSelectionKey(row.period, columnKey);
                    const selected = selection.has(selectionKey);
                    const selectable = isSelectable(row.period, columnKey);
                    const title = columnKey === "GSTR2X_pdf" && !column.actionable && cell.disabled
                      ? "TDS/TCS PDF download is unavailable."
                      : cell.meta?.files?.length
                        ? cell.meta.files.map((file) => `${file.fileName} (${file.fileSizeBytes} bytes)`).join("\n")
                        : cell.state;
                    return (
                      <td
                        key={selectionKey}
                        data-range-column={columnKey}
                        className={[
                          "downloads-cell",
                          `downloads-cell--${cell.state}`,
                          column.groupClass ? `downloads-cell--group-${column.groupClass}` : "",
                          hoveredColumn === columnKey ? "downloads-cell--column-hovered" : "",
                          selected ? "downloads-cell--selected" : "",
                          rangePreview?.has(selectionKey) ? "downloads-cell--range-preview" : "",
                          selectable ? "downloads-cell--actionable" : "",
                        ].join(" ")}
                        title={title}
                        onMouseEnter={() => onHoveredColumnChange(columnKey)}
                        onMouseLeave={() => onHoveredColumnChange("")}
                      >
                        <button
                          aria-label={`${row.label} ${column.reportLabel}`}
                          aria-pressed={selected}
                          className="downloads-cell__button"
                          disabled={!selectable}
                          type="button"
                          onPointerDown={(event) => {
                            if (!selectable || event.pointerType !== "mouse" || event.button !== 0 || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
                            drag.current = { anchor: { period: row.period, columnKey }, pointerId: event.pointerId, x: event.clientX, y: event.clientY };
                          }}
                          onClick={(e) => handleCellClick(e, row.period, columnKey, cell)}
                        >
                          <span className="downloads-cell__checkbox" />
                        </button>
                      </td>
                    );
                  })}
                  <td className="downloads-applications-link" />
                </tr>
                ))
                : null}
            </Fragment>
          ))}
        </tbody>
        </table>
      </div>
    </>
  );
}
