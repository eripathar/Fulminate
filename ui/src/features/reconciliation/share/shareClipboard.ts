import type { ShareDocument, ShareTable } from "./shareApi";
import { SHARE_BODY_FONT, SHARE_PALETTES, SHARE_TITLE_FONT, loadShareFonts, type ShareImageTheme } from "./shareImageTheme";
import { letterFlow, wrapText } from "./shareState";

const IMAGE_WIDTH = 1080;
const MAX_IMAGE_WIDTH = 2400;
const MAX_IMAGE_HEIGHT = 16000;
const OUTER = 32; // Canvas margin around the letter card.
const PADDING = 52; // Space inside the card.
const CARD_RADIUS = 4;
const BAND_RADIUS = 4;
const RULE_WIDTH = 56;
const RULE_HEIGHT = 4;

export class ShareCopyError extends Error {}

const BLOCKED = "Copying is blocked in this browser window. Use the desktop app or a secure (https) connection.";

/** Copy plain WhatsApp text only. */
export async function copyShareText(text: string): Promise<void> {
  if (!window.isSecureContext || !navigator.clipboard) throw new ShareCopyError(BLOCKED);
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    throw new ShareCopyError("Could not copy. Click inside the Share window and try again.");
  }
}

/** Copy the formatted email letter; apps that cannot paste formatting get the plain text. */
export async function copyShareHtml(html: string, text: string): Promise<void> {
  if (!window.isSecureContext || !navigator.clipboard?.write || typeof ClipboardItem === "undefined") {
    throw new ShareCopyError("Formatted copying is not supported here. Switch to Text, or use the desktop app.");
  }
  try {
    await navigator.clipboard.write([new ClipboardItem({
      "text/html": new Blob([html], { type: "text/html" }),
      "text/plain": new Blob([text], { type: "text/plain" }),
    })]);
  } catch {
    throw new ShareCopyError("Could not copy. Click inside the Share window and try again.");
  }
}

/** Draw the letter as a Fulminate-styled Light or Dark image and copy it as PNG. */
export async function copyShareImage(document: ShareDocument, theme: ShareImageTheme): Promise<void> {
  if (!window.isSecureContext || !navigator.clipboard?.write || typeof ClipboardItem === "undefined") {
    throw new ShareCopyError("Image copying is not supported here. Switch to Text, or use the desktop app.");
  }
  // The promise goes straight into the clipboard item so the copy keeps the user's click.
  const blob = renderLetterImage(document, theme);
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
  } catch {
    const reason = await blob.then(() => null, (error: unknown) => error);
    throw reason instanceof ShareCopyError ? reason : new ShareCopyError("Could not copy the image. Switch to Text, or try again.");
  }
}

type Block = { lines: string[]; font: string; color: string; gap: number; top: number; rule: boolean };
type LaidTable = { cells: string[][][]; numeric: boolean[]; totals: boolean; size: number; widths: number[]; width: number; heights: number[] };
type Laid = { kind: "text"; block: Block } | { kind: "table"; table: LaidTable };

/** Column widths, font size and row heights for one table; a cell may hold several lines. */
function layTable(table: ShareTable, probe: CanvasRenderingContext2D, room: number): LaidTable {
  const totals = table.totals.length > 0;
  const cells = [table.headers, ...table.rows, ...(totals ? [table.totals] : [])].map((row) => row.map((cell) => (cell ?? "").split("\n")));
  const font = (size: number, row: number) => cellFont(size, row === 0 ? 600 : totals && row === cells.length - 1 ? 700 : 400);
  const measure = (size: number) => table.headers.map((_, column) => Math.max(...cells.map((row, at) => {
    probe.font = font(size, at);
    return Math.max(...(row[column] ?? [""]).map((line) => probe.measureText(line).width));
  })) + 28);
  let size = 20;
  let widths = measure(size);
  while (size > 15 && widths.reduce((sum, width) => sum + width, 0) > room) widths = measure(--size);
  const heights = cells.map((row) => Math.round(size * 2) + (Math.max(...row.map((cell) => cell.length)) - 1) * Math.round(size * 1.4));
  return { cells, numeric: table.numeric, totals, size, widths, width: widths.reduce((sum, width) => sum + width, 0), heights };
}

function cellFont(size: number, weight: number): string {
  return `${weight} ${size}px ${SHARE_BODY_FONT}`;
}

async function renderLetterImage(doc: ShareDocument, theme: ShareImageTheme): Promise<Blob> {
  await loadShareFonts();
  const colors = SHARE_PALETTES[theme];
  const probe = window.document.createElement("canvas").getContext("2d");
  if (!probe) throw new ShareCopyError("Image rendering is unavailable here. Switch to Text.");
  const inset = OUTER + PADDING;
  const flow = letterFlow(doc);
  const tables = flow.flatMap((item) => (item.kind === "table" ? [layTable(item.table, probe, IMAGE_WIDTH - 2 * inset)] : []));
  const widest = Math.max(0, ...tables.map((table) => table.width));
  if (widest + 2 * inset > MAX_IMAGE_WIDTH) throw new ShareCopyError("This table is too wide for an image. Remove a column or switch to Text.");
  const width = Math.min(MAX_IMAGE_WIDTH, Math.max(IMAGE_WIDTH, Math.ceil(widest + 2 * inset)));
  const textWidth = width - 2 * inset;
  const lineHeight = (font: string) => Math.round(Number(/(\d+)px/.exec(font)?.[1] ?? 23) * 1.5);
  const laid: Laid[] = [];
  let tableAt = 0;
  flow.forEach((item, at) => {
    if (item.kind === "table") { laid.push({ kind: "table", table: tables[tableAt++] }); return; }
    const beforeTable = flow[at + 1]?.kind === "table";
    const style = {
      header: { font: `700 30px ${SHARE_TITLE_FONT}`, color: colors.ink, gap: 14, top: 0, rule: true },
      subheader: { font: `400 21px ${SHARE_BODY_FONT}`, color: colors.muted, gap: 30, top: 0, rule: false },
      title: { font: `700 24px ${SHARE_TITLE_FONT}`, color: colors.ink, gap: 12, top: 18, rule: false },
      body: { font: `${item.bold ? 700 : 400} 23px ${SHARE_BODY_FONT}`, color: colors.ink, gap: beforeTable ? 26 : 18, top: 0, rule: false },
    }[item.role];
    probe.font = style.font;
    laid.push({ kind: "text", block: { ...style, lines: wrapText(item.text, textWidth, (value) => probe.measureText(value).width) } });
  });
  const contentHeight = laid.reduce((sum, item) => sum + (item.kind === "table"
    ? item.table.heights.reduce((total, height) => total + height, 0) + 30
    : item.block.top + item.block.lines.length * lineHeight(item.block.font) + item.block.gap + (item.block.rule ? RULE_HEIGHT + 22 : 0)), 0);
  const height = Math.ceil(2 * inset + contentHeight + (doc.branding ? 40 : 0));
  if (height > MAX_IMAGE_HEIGHT) throw new ShareCopyError("This list is too long for one image. Switch to Text to copy everything.");

  const canvas = window.document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d")!;
  const band = (x: number, top: number, w: number, h: number, radius: number) => {
    context.beginPath();
    if (typeof context.roundRect === "function") context.roundRect(x, top, w, h, radius);
    else context.rect(x, top, w, h);
  };
  context.fillStyle = colors.canvas;
  context.fillRect(0, 0, width, height);
  band(OUTER + 0.5, OUTER + 0.5, width - 2 * OUTER - 1, height - 2 * OUTER - 1, CARD_RADIUS);
  context.fillStyle = colors.card;
  context.fill();
  context.strokeStyle = colors.cardBorder;
  context.lineWidth = 1;
  context.stroke();
  context.textBaseline = "top";
  let y = inset;
  const drawBlock = (item: Block) => {
    y += item.top;
    context.font = item.font;
    context.fillStyle = item.color;
    for (const line of item.lines) { context.fillText(line, inset, y); y += lineHeight(item.font); }
    if (item.rule) {
      y += 8;
      band(inset, y, RULE_WIDTH, RULE_HEIGHT, RULE_HEIGHT / 2);
      context.fillStyle = colors.accent;
      context.fill();
      y += RULE_HEIGHT + 14;
    }
    y += item.gap;
  };
  const drawTable = (table: LaidTable) => {
    const { cells, size, widths, heights } = table;
    const lastBody = cells.length - (table.totals ? 2 : 1);
    cells.forEach((row, index) => {
      const isHead = index === 0;
      const isTotal = table.totals && index === cells.length - 1;
      const rowHeight = heights[index];
      if (isHead || isTotal) {
        band(inset, y, table.width, rowHeight, BAND_RADIUS);
        context.fillStyle = isHead ? colors.headBg : colors.totalBg;
        context.fill();
      } else if (index % 2 === 0) {
        context.fillStyle = colors.zebra;
        context.fillRect(inset, y, table.width, rowHeight);
      }
      if (isTotal) { context.fillStyle = colors.totalRule; context.fillRect(inset, y, table.width, 1); }
      context.font = cellFont(size, isHead ? 600 : isTotal ? 700 : 400);
      context.fillStyle = isHead ? colors.headInk : colors.ink;
      let x = inset;
      row.forEach((lines, column) => {
        const right = table.numeric[column];
        context.textAlign = right ? "right" : "left";
        // Lines stack from the top so a difference and its amounts stay level across cells.
        lines.forEach((line, at) => context.fillText(line, right ? x + widths[column] - 14 : x + 14, y + (Math.round(size * 2) - size) / 2 + at * Math.round(size * 1.4)));
        x += widths[column];
      });
      context.textAlign = "left";
      if (!isHead && !isTotal && index < lastBody) { context.fillStyle = colors.grid; context.fillRect(inset, y + rowHeight - 1, table.width, 1); }
      y += rowHeight;
    });
    y += 30;
  };
  for (const item of laid) {
    if (item.kind === "table") drawTable(item.table);
    else drawBlock(item.block);
  }
  if (doc.branding) {
    context.font = `400 16px ${SHARE_BODY_FONT}`;
    context.fillStyle = colors.muted;
    context.textAlign = "right";
    context.fillText(doc.branding, width - inset, height - inset + 8);
  }
  return new Promise((resolve, reject) => canvas.toBlob(
    (blob) => (blob ? resolve(blob) : reject(new ShareCopyError("Could not create the image. Switch to Text."))),
    "image/png",
  ));
}
