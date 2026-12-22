import type { ClientRecord } from "../../features/clients/records";

export type DownloadsRouteKey = "downloads" | `downloads/${number}`;
export type RouteKey = "annual-package" | "select-client" | "filing-status" | "dashboard" | "income-tax" | DownloadsRouteKey | "notices" | "appeals" | "drc03" | "refund-status" | "automations" | "conso-gstr1" | "conso-gstr2b" | "conso-gstr3b" | "reco-1-3b" | "reco-3b-2b" | "reco-2b-books" | "reco-ewb-einv" | "reco-8a-2b";
export type MotionDirection = "forward" | "back";
export type ClientModalState = { mode: "create" } | { mode: "edit"; client: ClientRecord } | null;

export type ViewTransitionDocument = Document & {
  startViewTransition?: (callback: () => void) => void;
};

export function isDownloadsRoute(route: RouteKey): route is DownloadsRouteKey {
  return route === "downloads" || /^downloads\/[1-9]\d*$/.test(route);
}

export function getDownloadsPage(route: RouteKey): number {
  if (route === "downloads") return 1;
  const match = /^downloads\/(\d+)$/.exec(route);
  const page = match ? Number(match[1]) : 1;
  return page === 2 ? 2 : 1;
}

export function getDownloadsRoute(page: number): DownloadsRouteKey {
  return page === 2 ? "downloads/2" : "downloads";
}

export function getRouteFromHash(): RouteKey {
  const route = window.location.hash.replace(/^#\/?/, "").trim();
  if (route === "annual-package" || route === "preparation-package") return "annual-package";
  if (route === "dashboard") {
    return "dashboard";
  }
  if (route === "filing-status") {
    return "filing-status";
  }
  if (route === "income-tax") {
    return "income-tax";
  }
  if (route === "downloads" || route === "downloads/2") {
    return route;
  }
  if (route === "notices") {
    return "notices";
  }
  if (route === "appeals") {
    return "appeals";
  }
  if (route === "appeals-matrix") return "downloads/2";
  if (route === "drc03") {
    return "drc03";
  }
  if (route === "refund-status") return "refund-status";
  if (route === "automations") {
    return "automations";
  }
  if (route === "conso-gstr1" || route === "conso-gstr2b" || route === "conso-gstr3b") {
    return route;
  }
  if (route === "reco-3b-2b") {
    return "reco-3b-2b";
  }
  if (route === "reco-1-3b") {
    return "reco-1-3b";
  }
  if (route === "reco-2b-books") {
    return "reco-2b-books";
  }
  if (route === "reco-ewb-einv") {
    return "reco-ewb-einv";
  }
  if (route === "reco-8a-2b") return "reco-8a-2b";
  return "select-client";
}

export function getHashForRoute(route: RouteKey): string {
  if (route === "annual-package") return "/annual-package";
  if (isDownloadsRoute(route)) return `/${route}`;
  switch (route) {
    case "filing-status":
      return "/filing-status";
    case "dashboard":
      return "/dashboard";
    case "income-tax":
      return "/income-tax";
    case "notices":
      return "/notices";
    case "appeals":
      return "/appeals";
    case "drc03":
      return "/drc03";
    case "refund-status":
      return "/refund-status";
    case "automations":
      return "/automations";
    case "conso-gstr1":
      return "/conso-gstr1";
    case "conso-gstr2b":
      return "/conso-gstr2b";
    case "conso-gstr3b":
      return "/conso-gstr3b";
    case "reco-3b-2b":
      return "/reco-3b-2b";
    case "reco-1-3b":
      return "/reco-1-3b";
    case "reco-2b-books":
      return "/reco-2b-books";
    case "reco-ewb-einv":
      return "/reco-ewb-einv";
    case "reco-8a-2b": return "/reco-8a-2b";
    default:
      return "/select-client";
  }
}

export function shouldIgnoreBackShortcut(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tagName = target.tagName;
  return target.isContentEditable || tagName === "INPUT" || tagName === "TEXTAREA" || tagName === "SELECT";
}
