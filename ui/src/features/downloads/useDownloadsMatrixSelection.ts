import { useEffect, useMemo, useState } from "react";
import { makeSelectionKey } from "./downloadSelection";
import type { DownloadSelectionKey, DownloadsMatrix } from "./records";

function defaultCollapsed(fys: string[]): Record<string, boolean> {
  return Object.fromEntries(fys.map((fy, index) => [fy, index !== 0]));
}

export function useDownloadsMatrixSelection(matrix: DownloadsMatrix | undefined) {
  const [selection, setSelection] = useState<Set<DownloadSelectionKey>>(() => new Set());
  const [hoveredPeriod, setHoveredPeriod] = useState("");
  const [hoveredColumn, setHoveredColumn] = useState("");
  const [collapsedFys, setCollapsedFys] = useState<Record<string, boolean>>({});
  const rows = useMemo(() => matrix?.financialYears.flatMap((year) => year.rows) ?? [], [matrix]);
  const effectiveCollapsedFys = matrix ? { ...defaultCollapsed(matrix.financialYears.map((year) => year.fy)), ...collapsedFys } : {};
  const isSelectable = (period: string, columnKey: string) => {
    const cell = rows.find((row) => row.period === period)?.cells[columnKey] ?? matrix?.financialYears.find((year) => year.fy === period)?.annualCells?.[columnKey];
    return Boolean(cell?.actionable && !cell.disabled && ["missing", "corrupt", "available", "partial"].includes(cell.state));
  };
  const toggleKeys = (keys: DownloadSelectionKey[]) => setSelection((current) => {
    const next = new Set(current);
    const select = keys.some((key) => !next.has(key));
    keys.forEach((key) => select ? next.add(key) : next.delete(key));
    return next;
  });
  const toggleSelection = (period: string, columnKey: string) => {
    if (!isSelectable(period, columnKey)) return;
    toggleKeys([makeSelectionKey(period, columnKey)]);
  };
  const toggleRowSelection = (period: string) => toggleKeys(
    Object.keys(rows.find((row) => row.period === period)?.cells ?? {})
      .filter((key) => isSelectable(period, key)).map((key) => makeSelectionKey(period, key)),
  );
  const annualKeys = (fy: string) => Object.keys(matrix?.financialYears.find((year) => year.fy === fy)?.annualCells ?? {})
    .filter((key) => isSelectable(fy, key)).map((key) => makeSelectionKey(fy, key));
  const toggleFySelection = (fy: string) => toggleKeys([
    ...(matrix?.financialYears.find((year) => year.fy === fy)?.rows ?? []).flatMap((row) =>
      Object.keys(row.cells).filter((key) => isSelectable(row.period, key)).map((key) => makeSelectionKey(row.period, key))),
    ...annualKeys(fy),
  ]);
  const toggleFyColumnSelection = (fy: string, columnKey: string) => toggleKeys(
    [...(matrix?.financialYears.find((year) => year.fy === fy)?.rows ?? []).filter((row) => isSelectable(row.period, columnKey))
      .map((row) => makeSelectionKey(row.period, columnKey)), ...(isSelectable(fy, columnKey) ? [makeSelectionKey(fy, columnKey)] : [])],
  );
  const toggleAllSelection = () => toggleKeys([...rows.flatMap((row) =>
    Object.keys(row.cells).filter((key) => isSelectable(row.period, key)).map((key) => makeSelectionKey(row.period, key))),
    ...(matrix?.financialYears.flatMap((year) => annualKeys(year.fy)) ?? [])]);
  const toggleFyExpanded = (fy: string) => setCollapsedFys((current) => ({ ...current, [fy]: !effectiveCollapsedFys[fy] }));

  useEffect(() => {
    setSelection((current) => new Set([...current].filter((key) => {
      const [period, columnKey] = key.split(":");
      return isSelectable(period, columnKey);
    })));
  }, [matrix]);

  return { selection, setSelection, hoveredPeriod, hoveredColumn, collapsedFys: effectiveCollapsedFys, isSelectable, toggleSelection, toggleRowSelection, toggleFySelection, toggleFyColumnSelection, toggleAllSelection, toggleFyExpanded, setHoveredPeriod, setHoveredColumn };
}
