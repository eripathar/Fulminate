import type {
  DownloadConflictAction,
  DownloadJobBatch,
  DownloadSelectionItem,
  DownloadSelectionKey,
  DownloadsMatrix,
} from "./records";

function fyPeriodOrder(period: string): number {
  const mm = parseInt(period.slice(0, 2), 10);
  const yyyy = parseInt(period.slice(2), 10);
  const fyStart = mm >= 4 ? yyyy : yyyy - 1;
  const offset = mm >= 4 ? mm - 4 : mm + 8;
  return fyStart * 12 + offset;
}

const COLUMN_TO_DOWNLOAD = {
  GSTR1_zip: { browserDownloads: [] as string[][], apiReturnTypes: ["GSTR1"] },
  GSTR1_pdf: { browserDownloads: [["GSTR1", "pdf"]] as string[][], apiReturnTypes: [] as string[] },
  GSTR2A_json: { browserDownloads: [] as string[][], apiReturnTypes: ["GSTR2A"] },
  GSTR2B_json: { browserDownloads: [] as string[][], apiReturnTypes: ["GSTR2B"] },
  GSTR2B_excel: { browserDownloads: [["GSTR2B", "excel"]] as string[][], apiReturnTypes: [] as string[] },
  GSTR3B_json: { browserDownloads: [] as string[][], apiReturnTypes: ["GSTR3B"] },
  GSTR3B_pdf: { browserDownloads: [["GSTR3B", "pdf"]] as string[][], apiReturnTypes: [] as string[] },
  GSTR3B_sysgen_pdf: { browserDownloads: [["GSTR3B", "sysgen_pdf"]] as string[][], apiReturnTypes: [] as string[] },
  ECL: { browserDownloads: [["ECL", "csv"]] as string[][], apiReturnTypes: [] as string[] },
  ECRL: { browserDownloads: [["ECrL", "csv"]] as string[][], apiReturnTypes: [] as string[] },
  ECRR: { browserDownloads: [["ECRR", "csv"]] as string[][], apiReturnTypes: [] as string[] },
} as const;

type ActionableColumnKey = keyof typeof COLUMN_TO_DOWNLOAD;

function parseSelectionKey(value: DownloadSelectionKey): { period: string; columnKey: string } {
  const [period, columnKey] = value.split(":");
  return { period, columnKey };
}

export function makeSelectionKey(period: string, columnKey: string): DownloadSelectionKey {
  return `${period}:${columnKey}`;
}

export function buildSelectionItems(matrix: DownloadsMatrix | undefined, selection: Set<DownloadSelectionKey>): DownloadSelectionItem[] {
  if (!matrix) {
    return [];
  }
  const columnsByKey = new Map<string, { groupLabel: string; columnLabel: string }>();
  for (const group of matrix.groups) {
    for (const column of group.columns) {
      columnsByKey.set(column.key, {
        groupLabel: group.groupLabel,
        columnLabel: column.label,
      });
    }
  }

  const items: DownloadSelectionItem[] = [];
  for (const year of matrix.financialYears) {
    for (const [columnKey, cell] of Object.entries(year.annualCells ?? {})) {
      const key = makeSelectionKey(year.fy, columnKey);
      if (!selection.has(key)) continue;
      const columnMeta = columnsByKey.get(columnKey);
      items.push({ key, period: year.fy, periodLabel: year.label, fy: year.fy, columnKey,
        columnLabel: columnMeta?.columnLabel ?? columnKey, groupLabel: columnMeta?.groupLabel ?? "",
        state: cell.state, hasExistingResult: cell.state === "available" || cell.state === "partial",
        existingFiles: (cell.meta?.files ?? []).map((file) => ({ filePath: file.filePath, fileName: file.fileName,
          fileSizeBytes: file.fileSizeBytes, healthState: file.healthState })) });
    }
    for (const row of year.rows) {
      for (const [columnKey, cell] of Object.entries(row.cells)) {
        const key = makeSelectionKey(row.period, columnKey);
        if (!selection.has(key)) {
          continue;
        }
        const columnMeta = columnsByKey.get(columnKey);
        items.push({
          key,
          period: row.period,
          periodLabel: row.label,
          fy: year.fy,
          columnKey,
          columnLabel: columnMeta?.columnLabel ?? columnKey,
          groupLabel: columnMeta?.groupLabel ?? "",
          state: cell.state,
          hasExistingResult: cell.state === "available" || cell.state === "partial",
          existingFiles: (cell.meta?.files ?? []).map((file) => ({
            filePath: file.filePath,
            fileName: file.fileName,
            fileSizeBytes: file.fileSizeBytes,
            healthState: file.healthState,
          })),
        });
      }
    }
  }

  return items.sort((left, right) => left.fy.localeCompare(right.fy) ||
    (/^\d{6}$/.test(left.period) && /^\d{6}$/.test(right.period) ? fyPeriodOrder(left.period) - fyPeriodOrder(right.period) : left.period.localeCompare(right.period)) || left.columnKey.localeCompare(right.columnKey));
}

export function splitSelectionConflicts(items: DownloadSelectionItem[]): {
  downloadableItems: DownloadSelectionItem[];
  existingItems: DownloadSelectionItem[];
} {
  return {
    downloadableItems: items.filter((item) => !item.hasExistingResult),
    existingItems: items.filter((item) => item.hasExistingResult),
  };
}

export function buildDownloadBatches(selection: Set<DownloadSelectionKey>): DownloadJobBatch[] {
  const byPeriod = new Map<string, Set<ActionableColumnKey>>();
  for (const item of selection) {
    const { period, columnKey } = parseSelectionKey(item);
    if (!(columnKey in COLUMN_TO_DOWNLOAD)) {
      continue;
    }
    const periodSet = byPeriod.get(period) ?? new Set<ActionableColumnKey>();
    periodSet.add(columnKey as ActionableColumnKey);
    byPeriod.set(period, periodSet);
  }

  const grouped = new Map<string, DownloadJobBatch>();
  for (const [period, keys] of byPeriod) {
    const orderedKeys = Array.from(keys).sort();
    const browserDownloads = orderedKeys.flatMap((key) =>
      COLUMN_TO_DOWNLOAD[key].browserDownloads.map((download) => [...download]),
    );
    const apiReturnTypes = Array.from(
      new Set<string>(orderedKeys.flatMap((key) => [...COLUMN_TO_DOWNLOAD[key].apiReturnTypes])),
    ).sort();
    const signature = JSON.stringify({
      browserDownloads,
      apiReturnTypes,
    });
    const batch = grouped.get(signature) ?? {
      periods: [],
      browserDownloads,
      apiReturnTypes,
      signature,
    };
    batch.periods.push(period);
    grouped.set(signature, batch);
  }

  return Array.from(grouped.values())
    .map((batch) => ({
      ...batch,
      periods: batch.periods.sort((a, b) => fyPeriodOrder(a) - fyPeriodOrder(b)),
    }))
    .sort((left, right) => fyPeriodOrder(left.periods[0]) - fyPeriodOrder(right.periods[0]));
}

export function buildDownloadBatchesForItems(
  items: DownloadSelectionItem[],
  conflictAction: DownloadConflictAction,
): DownloadJobBatch[] {
  const effectiveKeys = items
    .filter((item) => item.state !== "available" || conflictAction === "overwrite")
    .map((item) => item.key);
  return buildDownloadBatches(new Set(effectiveKeys));
}

export function filterSelectionItemsForBatch(
  items: DownloadSelectionItem[],
  batch: DownloadJobBatch,
  conflictAction: DownloadConflictAction,
): DownloadSelectionItem[] {
  const matchingPeriods = new Set(batch.periods);
  const batchBrowserDownloads = new Set(batch.browserDownloads.map((download) => JSON.stringify(download)));
  const batchApiReturnTypes = new Set(batch.apiReturnTypes);
  return items.filter((item) => {
    if (!matchingPeriods.has(item.period)) {
      return false;
    }
    if (item.state === "available" && conflictAction !== "overwrite") {
      return false;
    }
    if (!(item.columnKey in COLUMN_TO_DOWNLOAD)) {
      return false;
    }
    const column = COLUMN_TO_DOWNLOAD[item.columnKey as ActionableColumnKey];
    return column.browserDownloads.every((download) => batchBrowserDownloads.has(JSON.stringify(download)))
      && column.apiReturnTypes.every((returnType) => batchApiReturnTypes.has(returnType));
  });
}
