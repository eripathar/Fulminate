import type { DownloadsMatrix } from "./records";

// Module visibility only; fiscal eligibility remains owned by the sidecar.
export function visibleDownloads(matrix: DownloadsMatrix | undefined, hasModule: (id: "download-api" | "ledgers") => boolean): DownloadsMatrix | undefined {
  if (!matrix) return undefined;
  const hidden = new Set<string>();
  if (!hasModule("download-api")) {
    hidden.add("GSTR2A_json");
    hidden.add("GSTR3B_json");
  }
  if (!hasModule("ledgers")) {
    hidden.add("ECL");
    hidden.add("ECRL");
    hidden.add("ECRR");
  }
  return {
    ...matrix,
    groups: matrix.groups
      .map((group) => ({ ...group, columns: group.columns.filter((column) => !hidden.has(column.key)) }))
      .filter((group) => group.columns.length > 0),
    financialYears: matrix.financialYears.map((year) => ({
      ...year,
      columnSummaries: Object.fromEntries(Object.entries(year.columnSummaries).filter(([key]) => !hidden.has(key))),
      rows: year.rows.map((row) => ({
        ...row,
        cells: Object.fromEntries(Object.entries(row.cells).filter(([key]) => !hidden.has(key))),
      })),
    })),
  };
}
