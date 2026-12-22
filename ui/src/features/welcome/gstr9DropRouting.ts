import type { DroppedItem, WorkbookSource } from "./useGstr9Workbook";

/** Sorts one mixed drop or paste into the GSTR-9 opening screen's boxes by file extension. */
export type DropKind = "pdf" | "table8a" | "table2b";
export type Boxes = { files: Partial<Record<number, WorkbookSource>>; eightA: WorkbookSource[]; twoB: WorkbookSource[] };
export type BoxLimits = { table8a: number; table2b: number };
export type SortResult = { next: Boxes; message: string; isError: boolean };

const KIND_BY_EXTENSION: Record<string, DropKind> = { pdf: "pdf", xlsx: "table8a", zip: "table8a", json: "table2b" };
const NAMED_REFUSALS = 3;

export function dropKindOf(name: string): DropKind | null {
  const extension = name.toLowerCase().match(/\.([a-z0-9]+)$/)?.[1] ?? "";
  return KIND_BY_EXTENSION[extension] ?? null;
}

/** "a.docx, b.png and 3 more" */
export function nameList(names: readonly string[]): string {
  const shown = names.slice(0, NAMED_REFUSALS).join(", ");
  return names.length > NAMED_REFUSALS ? `${shown} and ${names.length - NAMED_REFUSALS} more` : shown;
}

function addedSummary(pdf: number, table8a: number, table2b: number): string {
  const parts = [
    pdf ? `${pdf} PDF${pdf === 1 ? "" : "s"}` : "",
    table8a ? `${table8a} Table 8A part${table8a === 1 ? "" : "s"}` : "",
    table2b ? `${table2b} GSTR-2B file${table2b === 1 ? "" : "s"}` : "",
  ].filter(Boolean);
  if (!parts.length) return "";
  return `Added ${parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0]}.`;
}

/** Same ids as each box's own upload and path handlers, so duplicates are recognised. */
function sourceFor(kind: DropKind, { name, file, path }: DroppedItem): WorkbookSource {
  if (path || !file) return { id: path ?? name, label: name };
  return { id: kind === "pdf" ? file.name : `upload:${file.name}:${file.size}:${file.lastModified}`, label: file.name, file };
}

function newSources(kind: DropKind, items: DroppedItem[], existing: WorkbookSource[]): WorkbookSource[] {
  const sources = items.map((item) => sourceFor(kind, item));
  return sources.filter((source, index) => sources.findIndex((item) => item.id === source.id) === index
    && !existing.some((item) => item.id === source.id));
}

/** Decides where every file goes; nothing is overwritten silently and each group keeps its limit. */
export function sortIntoBoxes(current: Boxes, items: readonly DroppedItem[], folders: readonly string[], limits: BoxLimits): SortResult {
  const groups: Record<DropKind, DroppedItem[]> = { pdf: [], table8a: [], table2b: [] };
  const refused: string[] = [];
  for (const item of items) {
    const kind = dropKindOf(item.name);
    if (kind) groups[kind].push(item);
    else refused.push(item.name);
  }
  const next: Boxes = { files: { ...current.files }, eightA: current.eightA, twoB: current.twoB };
  const problems: string[] = [];
  if (folders.length) problems.push("Drop files, not folders.");
  if (refused.length) problems.push(`Not added: ${nameList(refused)}. Only PDF, Excel/Zip and JSON files are accepted.`);

  let pdfs = 0;
  const chosen = [current.files[0], current.files[1]].filter((source): source is WorkbookSource => Boolean(source));
  const isChosen = (source: WorkbookSource) => chosen.some((item) => item.id === source.id);
  const incoming = newSources("pdf", groups.pdf, []);
  if (incoming.length > 2) problems.push("Select at most two PDF files.");
  else if (incoming.length === 2) {
    // A pair replaces both boxes; the sidecar puts system-computed and draft in the right order.
    if (!incoming.every(isChosen)) {
      next.files = { 0: incoming[0], 1: incoming[1] };
      pdfs = 2;
    }
  } else if (incoming.length === 1 && !isChosen(incoming[0])) {
    const empty = !current.files[0] ? 0 : !current.files[1] ? 1 : -1;
    if (empty < 0) problems.push("Both PDF boxes are filled. Remove a PDF first.");
    else {
      next.files[empty] = incoming[0];
      pdfs = 1;
    }
  }

  const eightA = newSources("table8a", groups.table8a, current.eightA);
  if (current.eightA.length + eightA.length > limits.table8a) problems.push(`Select at most ${limits.table8a} Table 8A files.`);
  else next.eightA = [...current.eightA, ...eightA];

  const twoB = newSources("table2b", groups.table2b, current.twoB);
  if (current.twoB.length + twoB.length > limits.table2b) problems.push(`Select at most ${limits.table2b} GSTR-2B files.`);
  else next.twoB = [...current.twoB, ...twoB];

  const summary = addedSummary(pdfs, next.eightA.length - current.eightA.length, next.twoB.length - current.twoB.length);
  if (problems.length) return { next, message: [...problems, summary].filter(Boolean).join(" "), isError: true };
  return { next, message: summary || (items.length ? "These files are already added." : ""), isError: false };
}
