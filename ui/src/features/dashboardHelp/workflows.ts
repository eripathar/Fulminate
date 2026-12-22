type Anchor = () => HTMLElement | undefined;
type GuideField = HTMLInputElement | HTMLSelectElement;
export type FilledFields = Map<GuideField, { original: string; example: string; display: string }>;

export type GuideStep = {
  scene: "dashboard" | "page" | "result";
  title: string;
  description: string;
  target: Anchor;
  fill?: (filled: FilledFields) => string;
  interact?: boolean;
  allowedElements?: string[];
  pause?: boolean;
  openNext?: boolean;
  ready?: Anchor;
  followClick?: boolean;
  featured?: boolean;
  absent?: string;
};

export type GuideGroup = {
  label: string;
  description: string;
  choices: string[];
  selector: string;
  page: string;
  steps: (label: string) => GuideStep[];
};

export const dashboard = '[data-testid="dashboard-page"]';
const consoPage = '[data-testid="conso-page"]';
const recoPage = ".purchase-page:not(" + consoPage + ")";
const noticesPage = ".notices-page";
const period = () => find(".topbar-range-selector__fields") || find('button[aria-label="Change period"]');
const quickPeriod = ".topbar-range-selector__quick-select";
const returnCard = (label: string) => named(find(consoPage), ".preco-basic__section h3", label)?.closest("section") ?? undefined;
const consoAdvanced = '[aria-label="Advanced Conso Settings"]';
const recoAdvanced = '[aria-label="Advanced Algo Settings"]';
const recoGeneral = '[aria-label="Advanced Reco Settings"]';
const filters = ".page-header__filters";
const recoFileCard = (position: number) => {
  const page = find(recoPage);
  return page && all(".ui-reco-workspace__grid > .preco-basic__column", page).filter(visible)[position];
};
const normalize = (text: string | null) => (text ?? "").trim().replace(/\s+/g, " ");
export const all = (selector: string, root: ParentNode = document) => [...root.querySelectorAll<HTMLElement>(selector)];
export const visible = (element: HTMLElement) => element.getClientRects().length > 0 && getComputedStyle(element).visibility !== "hidden";
export const find = (selector: string, root: ParentNode = document) => all(selector, root).find(visible);
export const named = (root: ParentNode | undefined, selector: string, label: string) => root && all(selector, root).find((node) =>
  visible(node) && (node.getAttribute("aria-label") === label || normalize(node.textContent) === label));
export const nav = (label: string, selector: string) => () => named(find(dashboard), selector, label);
const consoLauncher = ".dashboard-conso-row__main";
const card = ".dashboard-launcher-card";
const btn = (root: string, label: string) => named(find(root), "button", label);
export const canClick = (button: HTMLElement | undefined | null): button is HTMLButtonElement =>
  button instanceof HTMLButtonElement && !button.disabled && button.getAttribute("aria-disabled") !== "true";
const fromPage = (page: string, selector: string) => () => find(page) && find(selector, find(page));
export const isModal = (node: HTMLElement | undefined): node is HTMLElement => Boolean(node?.matches('[role="dialog"][aria-modal="true"]'));
const dialogs = () => all('[role="dialog"][aria-modal="true"]').filter(visible);

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
export async function waitFor(lookup: Anchor, seconds: number, current: () => boolean) {
  const deadline = performance.now() + seconds * 1000;
  while (current()) {
    const target = lookup();
    if (target) return target;
    if (performance.now() >= deadline) return undefined;
    await delay(50);
  }
}

function item(scene: GuideStep["scene"], title: string, description: string, target: Anchor, extra: Partial<GuideStep> = {}): GuideStep {
  return { scene, title, description, target, ...extra };
}
function fillValue(filled: FilledFields, field: GuideField | undefined, value: string, label: string) {
  if (!field || field.disabled || field instanceof HTMLInputElement && field.readOnly) return "";
  const previous = filled.get(field);
  if (previous) return field.value === previous.example ? label + " is set to " + previous.display + " for this walkthrough." : "";
  if (field instanceof HTMLSelectElement && ![...field.options].some((option) => option.value === value && !option.disabled)) return "";
  const original = field.value;
  changeValue(field, value);
  const display = field instanceof HTMLSelectElement ? normalize(field.selectedOptions[0]?.textContent ?? value) : value;
  filled.set(field, { original, example: value, display });
  field.classList.add("fulminate-guide-filled");
  return label + " is set to " + display + " for this walkthrough.";
}

export function changeValue(field: GuideField, value: string) {
  const proto = field instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value")?.set?.call(field, value);
  field.dispatchEvent(new Event(field instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
}

function consoValidation() {
  const field = find(consoPage + ' select[id$="-validation-source"]');
  return field instanceof HTMLSelectElement ? field : undefined;
}

function recoDateTolerance() {
  const page = find(recoPage);
  const label = page && all("label.preco-basic__field", page).find((field) =>
    normalize(field.querySelector("span")?.textContent ?? "") === "Doc. Date (days)");
  return label?.querySelector<HTMLInputElement>('input[inputmode="numeric"]') ?? undefined;
}

function conso(label: string): GuideStep[] {
  return [
    item("dashboard", label + " Conso", "The return name opens the Conso setup. The adjacent Quick export runs with the existing setup and validation.", nav(label, consoLauncher)),
    item("page", "Pick the months to include", "Click From or To and pick a month. Use the same month in both boxes for a single month.", period,
      { interact: true, allowedElements: [quickPeriod, ".workspace-mobile-period-popover"] }),
    item("page", "Import files or use existing downloads", "Choose Existing to use files already downloaded for these months. Choose Import, then Browse, to add files from your computer.", () => returnCard(label),
      { interact: true, pause: true }),
    item("page", "Choose how to check your totals", label === "GSTR 2B" ? "Use Validate with to compare your totals against the GSTR 3B PDF. Under Amendments, choose whether to use the latest amount, the change, or the original portal entries." :
      "Use Validate with to choose whether to compare your totals.", consoValidation,
      { fill: (filled) => fillValue(filled, consoValidation(), "none", "Validate with") }),
    item("page", "Open Advanced settings", "Next opens Advanced so you can see the options for your workbook.", () => btn(consoPage, "Advanced"), { openNext: true }),
    item("page", "Choose what goes in the workbook", "Review which extras are included, such as subtotals or a filter by type. These choices may save as soon as you change them.", () => find(consoAdvanced),
      { ready: () => find(consoAdvanced), followClick: true }),
    item("page", "Run Conso", "When your files and settings are ready, choose Use app, then click Run Conso. Resume when the workbook is ready.", () => btn(consoPage, "Run Conso"),
      { pause: true, featured: true }),
    item("result", "Check the result and open the workbook", "Look for any months that are missing or totals that differ. Use Open File or Download to get the workbook.", () => dialogs().find((dialog) => /^(Consolidation |No consolidation file)/.test(dialog.getAttribute("aria-label") || "")),
      { absent: "A completed run is needed to show the actual results dialog." })
  ];
}

function reco(label: string): GuideStep[] {
  const outward = label === "EWB / EINV";
  return [
    item("dashboard", label, "Start from this Reco option in the GST dashboard. The input and review steps depend on the comparison you choose.", nav(label, card)),
    item("page", "Choose the first set of records", outward ? "Start with GSTR 1 or your sales register." : "Use Existing to work with files you already have, or Import to add files.", () => recoFileCard(0), { interact: true, pause: true }),
    item("page", "Add the files to compare", outward ? "Choose where your E-Way Bill files came from, then browse for the files." : "Browse for the other file. If you're adding a books workbook, check the invoice columns before you continue.", () => recoFileCard(1), { interact: true, pause: true }),
    item("page", "Decide which differences are okay", "Set how far apart two dates or amounts can be before you need to review the difference.", () => recoDateTolerance()?.closest<HTMLElement>(".preco-basic__section") ?? btn(recoPage, "Advanced")?.closest<HTMLElement>(".preco-basic__section") ?? undefined,
      { fill: (filled) => {
        const field = recoDateTolerance();
        if (!field || !/^\d*$/.test(field.value) || Number(field.value) >= 365) return "";
        return fillValue(filled, field, String(Math.max(2, Number(field.value) + 1)), "Document date tolerance");
      } }),
    item("page", "Open Advanced settings", "Next opens Advanced, where you can fine-tune how records are compared.", () => btn(recoPage, "Advanced"), { openNext: true }),
    item("page", "Review comparison options", "Review the rules Fulminate uses when dates, invoice numbers, or amounts differ.", () => find(recoAdvanced),
      { ready: () => find(recoAdvanced), followClick: true }),
    item("page", "Open workbook settings", "Next opens More, where you can choose what to include in the workbook.", () => btn(recoPage, "More"), { openNext: true }),
    item("page", "Review workbook options", "Choose what to include. Save & Close keeps your choices. Save & Run also starts the comparison.", () => find(recoGeneral),
      { ready: () => find(recoGeneral), followClick: true }),
    item("page", "Run the comparison", "Choose Use app and click Run Reco when both files are ready. Resume when Fulminate shows a review screen or result.", () => btn(recoPage, "Run Reco") || find(recoPage + " .purchase-button--primary"), { pause: true, featured: true }),
    item("result", "Review before exporting", "Check any review phases shown for your comparison, including duplicate or ambiguous rows, tax basis, or missing inputs. When the run completes, use the result to open or download the workbook.",
      () => find(".purchase-status-card--success") || dialogs().filter((node) => !find(recoAdvanced) && !find(recoGeneral) && !node.matches(".purchase-status-card--activity")).slice(-1)[0],
      { absent: "Start a comparison and reach its review or result to highlight that screen.", pause: true })
  ];
}

function notices(): GuideStep[] {
  return [
    item("dashboard", "Notice Status", "Open GST Notices & Orders from the main dashboard.", nav("Notice Status", card)),
    item("page", "Check for notices", "Sync checks for notice entries on the portal. The Refresh local notices button reloads the local view.", () => btn(noticesPage, "Sync"), { pause: true }),
    item("page", "Filter the list", "Use the status filters to focus on notices that need attention.", fromPage(noticesPage, filters),
      { fill: () => {
        const filter = find(noticesPage + " .page-header__filter--overdue");
        if (!canClick(filter) || filter.classList.contains("page-header__filter--active")) return "";
        filter.click();
        return "The guide selected Overdue. Switch to All to see the complete list.";
      } }),
    item("page", "Edit and review history", "Open a case to review its status, notes, and history where available.", () => find(noticesPage + " .portal-case-edit"), { pause: true }),
    item("page", "Export the visible list", "Export notices creates a workbook from the current view. Review the filters before exporting.", fromPage(noticesPage, '[aria-label="Export notices"]'))
  ];
}

export const groups: GuideGroup[] = [
  { label: "Consolidation", description: "Combine returns into one workbook.", choices: ["GSTR 2B", "GSTR 3B"],
    selector: consoLauncher, page: consoPage, steps: conso },
  { label: "Reconciliation", description: "Compare files and review differences.",
    choices: ["GSTR 2B vs Books", "GSTR 1 vs Books", "EWB / EINV", "Random", "GSTR 8A vs 2B"],
    selector: card, page: recoPage, steps: reco },
  { label: "Notices", description: "Find and review GST notices.", choices: ["Notice Status"],
    selector: card, page: noticesPage, steps: notices }
];
