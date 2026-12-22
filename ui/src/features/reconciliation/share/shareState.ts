/** Pure Share dialog helpers. Wording, amounts and totals come from the sidecar. */

export type ShareColumnKey = "invoice_no" | "date" | "gstin" | "supplier" | "invoice_value" | "gst";

export const SHARE_COLUMNS: { key: ShareColumnKey; label: string }[] = [
  { key: "invoice_no", label: "Inv. No." },
  { key: "date", label: "Date" },
  { key: "gstin", label: "GSTIN" },
  { key: "supplier", label: "Supplier" },
  { key: "invoice_value", label: "Inv. Value" },
  { key: "gst", label: "GST" },
];

export const DEFAULT_SHARE_COLUMNS: Record<"client" | "supplier", ShareColumnKey[]> = {
  client: ["invoice_no", "date", "supplier", "invoice_value", "gst"],
  supplier: ["invoice_no", "date", "invoice_value", "gst"],
};

/** Toggle one column, keeping canonical order and at least one selected column. */
export function toggleShareColumn(selected: ShareColumnKey[], key: ShareColumnKey): ShareColumnKey[] {
  const next = selected.includes(key) ? selected.filter((item) => item !== key) : [...selected, key];
  if (!next.length) return selected;
  return SHARE_COLUMNS.map((column) => column.key).filter((item) => next.includes(item));
}

/** Split WhatsApp-style *bold* markup into preview segments; the copied text keeps the markup. */
export function whatsAppSegments(line: string): { text: string; bold: boolean }[] {
  const segments: { text: string; bold: boolean }[] = [];
  const pattern = /\*([^*\n]+)\*/g;
  let cursor = 0;
  for (let match = pattern.exec(line); match; match = pattern.exec(line)) {
    if (match.index > cursor) segments.push({ text: line.slice(cursor, match.index), bold: false });
    segments.push({ text: match[1], bold: true });
    cursor = match.index + match[0].length;
  }
  if (cursor < line.length || !segments.length) segments.push({ text: line.slice(cursor), bold: false });
  return segments;
}

/** A copied mark is valid only for the exact content and format that was copied. */
export function copySignature(mode: "text" | "image" | "html", message: { body: string; html: string }): string {
  return `${mode}\u0000${message.body}\u0000${message.html}`;
}

/** Wrap text into lines no wider than maxWidth using the supplied measure function. */
export function wrapText(text: string, maxWidth: number, measure: (value: string) => number): string[] {
  const lines: string[] = [];
  for (const paragraph of text.split("\n")) {
    let line = "";
    for (const word of paragraph.split(/\s+/).filter(Boolean)) {
      const candidate = line ? `${line} ${word}` : word;
      if (!line || measure(candidate) <= maxWidth) {
        line = candidate;
        continue;
      }
      lines.push(line);
      line = word;
    }
    lines.push(line);
  }
  return lines;
}

export type ShareFindingKey = "books_only" | "two_b_only" | "mismatch";

/** Lists in the canonical order of a combined letter. */
export const SHARE_FINDINGS: { key: ShareFindingKey; label: string }[] = [
  { key: "books_only", label: "In Books, not in 2B" },
  { key: "two_b_only", label: "In 2B, not in books" },
  { key: "mismatch", label: "Mismatches" },
];

/** Toggle one list, keeping canonical order and at least one selected list. */
export function toggleShareFinding(selected: ShareFindingKey[], key: ShareFindingKey): ShareFindingKey[] {
  const next = selected.includes(key) ? selected.filter((item) => item !== key) : [...selected, key];
  if (!next.length) return selected;
  return SHARE_FINDINGS.map((finding) => finding.key).filter((item) => next.includes(item));
}

/** "1 not in 2B · 2 mismatches": what one supplier's combined letter contains. */
export function sectionSummary(sections: { finding: ShareFindingKey; count: number }[]): string {
  const noun: Record<ShareFindingKey, [string, string]> = {
    books_only: ["not in 2B", "not in 2B"], two_b_only: ["not in books", "not in books"], mismatch: ["mismatch", "mismatches"],
  };
  return sections.map(({ finding, count }) => `${count} ${noun[finding][count === 1 ? 0 : 1]}`).join(" · ");
}

type FlowTable = { headers: string[]; rows: string[][]; totals: string[]; numeric: boolean[] };
type FlowDocument = {
  header: string; subheader: string; greeting: string; introduction: string; branding: string;
  table?: FlowTable;
  sections?: { title: string; introduction: string; table: FlowTable; paragraphs: { text: string; bold: boolean }[] }[];
  paragraphs: { text: string; bold: boolean }[];
};
export type LetterItem =
  | { kind: "text"; role: "header" | "subheader" | "title" | "body"; text: string; bold: boolean }
  | { kind: "table"; table: FlowTable };

/** The letter in reading order, for renderers that draw it: a single-list letter or one with sections. */
export function letterFlow(doc: FlowDocument): LetterItem[] {
  const text = (role: "header" | "subheader" | "title" | "body", value: string, bold = false): LetterItem => ({ kind: "text", role, text: value, bold });
  const items: LetterItem[] = [];
  if (doc.header) items.push(text("header", doc.header, true));
  if (doc.subheader) items.push(text("subheader", doc.subheader));
  items.push(text("body", doc.greeting), text("body", doc.introduction));
  const sections = doc.sections ?? (doc.table ? [{ title: "", introduction: "", table: doc.table, paragraphs: [] }] : []);
  for (const section of sections) {
    if (section.title) items.push(text("title", section.title, true));
    if (section.introduction) items.push(text("body", section.introduction));
    items.push({ kind: "table", table: section.table });
    for (const paragraph of section.paragraphs) items.push(text("body", paragraph.text, paragraph.bold));
  }
  for (const paragraph of doc.paragraphs) items.push(text("body", paragraph.text, paragraph.bold));
  return items;
}

const PLAIN_COLUMN_GAP = "   ";

/** A table as padded columns; amounts align right and a multi-line cell takes extra lines. */
function plainTable(table: FlowTable): string {
  const rows = [table.headers, ...table.rows, ...(table.totals.length ? [table.totals] : [])].map((row) => table.headers.map((_, column) => (row[column] ?? "").split("\n")));
  const widths = table.headers.map((_, column) => Math.max(...rows.flatMap((row) => row[column].map((line) => line.length))));
  return rows.flatMap((row) => Array.from({ length: Math.max(...row.map((cell) => cell.length)) }, (_, at) => row
    .map((cell, column) => (table.numeric[column] ? (cell[at] ?? "").padStart(widths[column]) : (cell[at] ?? "").padEnd(widths[column])))
    .join(PLAIN_COLUMN_GAP).trimEnd())).join("\n");
}

/** The letter as plain text for apps that cannot paste formatting, so it says what the formatted copy says. */
export function letterPlainText(doc: FlowDocument): string {
  const blocks = letterFlow(doc).map((item) => (item.kind === "table" ? plainTable(item.table) : item.text)).filter(Boolean);
  if (doc.branding) blocks.push(doc.branding);
  return blocks.join("\n\n");
}
import type { ShareRender, ShareRenderOptions } from "./shareApi";

export function shareRenderKey(options: ShareRenderOptions): string {
  return JSON.stringify(options);
}

export function currentShareRender(render: (ShareRender & { key: string }) | null, key: string): ShareRender | null {
  return render?.key === key ? render : null;
}

