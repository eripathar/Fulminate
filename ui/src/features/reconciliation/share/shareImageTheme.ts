import type { CSSProperties } from "react";

/** Light or Dark look for the shared image and email HTML. */
export type ShareImageTheme = "light" | "dark";

export type SharePalette = {
  canvas: string; card: string; cardBorder: string; ink: string; muted: string; accent: string;
  headBg: string; headInk: string; zebra: string; grid: string; totalBg: string; totalRule: string;
};

// Opaque copies of the Fulminate Light (warm pearl) and Dark (editorial graphite + gold) tokens in
// theme-tokens.css. They are fixed because the image leaves the app and cannot follow its theme.
export const SHARE_PALETTES: Record<ShareImageTheme, SharePalette> = {
  light: {
    canvas: "#f6f1e7", card: "#ffffff", cardBorder: "#e2d9ca", ink: "#1d2633", muted: "#59606b", accent: "#d9a400",
    headBg: "#fff1c7", headInk: "#785700", zebra: "#fbf8f2", grid: "#ece5d8", totalBg: "#f8f3ea", totalRule: "#cec3b2",
  },
  dark: {
    canvas: "#10141a", card: "#1a1f27", cardBorder: "#2a303a", ink: "#dfe2eb", muted: "#a6a196", accent: "#ffc637",
    headBg: "#313029", headInk: "#ffc637", zebra: "#1e232b", grid: "#2a303a", totalBg: "#222830", totalRule: "#4a4f58",
  },
};

export const SHARE_TITLE_FONT = "Manrope, Inter, system-ui, sans-serif";
export const SHARE_BODY_FONT = "Inter, system-ui, 'Segoe UI', sans-serif";

/** The theme the app shows now, used as the starting image theme. */
export function appImageTheme(): ShareImageTheme {
  return window.document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
}

/** The same palette as CSS variables, so the preview matches the copied image exactly. */
export function sharePaletteStyle(theme: ShareImageTheme): CSSProperties {
  const palette = SHARE_PALETTES[theme];
  return Object.fromEntries(Object.entries(palette).map(([key, value]) => [`--share-${key}`, value])) as CSSProperties;
}

/** Colour the email letter with the same palette as inline styles, the only styling mail apps keep. */
export function themeLetterHtml(html: string, theme: ShareImageTheme): string {
  const colors = SHARE_PALETTES[theme];
  const root = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html").body.firstElementChild as HTMLElement;
  const paint = (selector: string, css: string) => root.querySelectorAll<HTMLElement>(selector).forEach((node) => { node.style.cssText += css; });
  paint("th, td", `border-bottom:1px solid ${colors.grid};color:${colors.ink};`); // Tables do not inherit text colour everywhere.
  paint("thead th", `background:${colors.headBg};color:${colors.headInk};font-weight:600;`);
  paint("tbody tr:nth-child(even) td", `background:${colors.zebra};`);
  paint("tfoot th", `background:${colors.totalBg};border-top:1px solid ${colors.totalRule};`);
  paint('[data-part="subheader"]', `color:${colors.muted};`);
  paint('[data-part$="-title"]', `margin-top:20px;font-family:${SHARE_TITLE_FONT};font-size:16px;`);
  const header = root.querySelector<HTMLElement>('[data-part="header"]');
  if (header) {
    header.style.cssText += `font-family:${SHARE_TITLE_FONT};font-size:20px;margin-bottom:6px;`;
    header.insertAdjacentHTML("afterend", `<div style="width:36px;height:3px;margin:0 0 14px;border-radius:2px;background:${colors.accent}"></div>`);
  }
  return `<div style="background:${colors.canvas};padding:16px"><div style="background:${colors.card};color:${colors.ink};border:1px solid ${colors.cardBorder};`
    + `border-radius:4px;padding:24px;font-family:${SHARE_BODY_FONT};font-size:14px;line-height:1.55">${root.innerHTML}</div></div>`;
}

/** Make sure the app fonts are ready before the canvas measures text; falls back silently. */
export async function loadShareFonts(): Promise<void> {
  if (!window.document.fonts) return;
  await Promise.all(["400 20px Inter", "600 20px Inter", "700 20px Inter", "700 30px Manrope"]
    .map((font) => window.document.fonts.load(font).catch(() => [])));
}
