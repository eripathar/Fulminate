import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { SidebarRouteKey } from "../shell/Sidebar";
import { getHashForRoute, getRouteFromHash, isDownloadsRoute, shouldIgnoreBackShortcut, type MotionDirection, type RouteKey, type ViewTransitionDocument } from "./routeState";

export function useWorkspaceNavigation() {
  // Every workspace entry starts at client selection, including restored sign-ins.
  // Read the hash only for navigation after entry, not as the initial destination.
  const [route, setRoute] = useState<RouteKey>("select-client");
  const [motionDirection, setMotionDirection] = useState<MotionDirection>("forward");
  const routeRef = useRef(route);
  const filingStatusReturnRouteRef = useRef<RouteKey>("select-client");

  useEffect(() => {
    window.history.replaceState(null, "", `#${getHashForRoute("select-client")}`);
  }, []);

  useEffect(() => {
    routeRef.current = route;
  }, [route]);

  const navigateToRoute = useCallback((nextRoute: RouteKey, direction: MotionDirection = "forward") => {
    const applyNavigation = () => {
      setMotionDirection(direction);
      setRoute(nextRoute);
      const nextHash = getHashForRoute(nextRoute);
      if (window.location.hash !== `#${nextHash}`) {
        window.location.hash = nextHash;
      }
    };

    // Dashboard/Income Tax entries and exits must not retain a snapshot of the
    // Filing Status scene. Their route-scene class supplies the normal
    // directional animation instead.
    const isWorkspaceModuleTransition = routeRef.current === "dashboard"
      || routeRef.current.startsWith("conso-")
      || routeRef.current === "income-tax"
      || nextRoute === "dashboard"
      || nextRoute.startsWith("conso-")
      || nextRoute === "income-tax";
    const shouldUseViewTransition = !isWorkspaceModuleTransition;
    const transitionDocument = document as ViewTransitionDocument;
    if (shouldUseViewTransition && typeof transitionDocument.startViewTransition === "function") {
      transitionDocument.startViewTransition(applyNavigation);
      return;
    }

    applyNavigation();
  }, []);

  useEffect(() => {
    const onHashChange = () => {
      const nextRoute = getRouteFromHash();
      if (nextRoute !== routeRef.current) {
        setMotionDirection(nextRoute === "select-client" ? "back" : "forward");
      }
      setRoute(nextRoute);
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const navigateBackToClientSelection = useCallback(() => {
    if (routeRef.current === "select-client") {
      return;
    }
    navigateToRoute("select-client", "back");
  }, [navigateToRoute]);

  const navigateToFilingStatus = useCallback(() => {
    if (routeRef.current === "filing-status") {
      navigateToRoute(filingStatusReturnRouteRef.current, "back");
      return;
    }
    filingStatusReturnRouteRef.current = routeRef.current;
    navigateToRoute("filing-status", "forward");
  }, [navigateToRoute]);

  const navigateBackFromFilingStatus = useCallback(() => {
    navigateToRoute(filingStatusReturnRouteRef.current, "back");
  }, [navigateToRoute]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "F2") {
        if (shouldIgnoreBackShortcut(event.target)) {
          return;
        }
        event.preventDefault();
        window.dispatchEvent(new Event("gst:focus-date-from"));
        return;
      }

      if (!event.altKey || event.key !== "ArrowLeft") {
        return;
      }
      if (routeRef.current === "select-client" || shouldIgnoreBackShortcut(event.target)) {
        return;
      }
      event.preventDefault();
      navigateBackToClientSelection();
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [navigateBackToClientSelection]);

  const navigateFromSidebar = useCallback(
    (target: SidebarRouteKey) => {
      if (route === "income-tax" && target !== "downloads") {
        return;
      }
      if (target === "dashboard") {
        navigateToRoute("dashboard", route === "select-client" ? "forward" : "back");
        return;
      }
      if (target === "downloads") {
        if (route === "income-tax") {
          navigateToRoute("income-tax", "forward");
          return;
        }
        navigateToRoute("downloads", "forward");
        return;
      }
      if (target === "notices") {
        navigateToRoute("notices", "forward");
        return;
      }
      if (target === "automations") {
        navigateToRoute("automations", "forward");
      }
    },
    [navigateToRoute, route],
  );

  const activeSidebarRoute = useMemo<SidebarRouteKey | undefined>(() => {
    if (route === "dashboard" || route.startsWith("conso-")) {
      return "dashboard";
    }
    if (isDownloadsRoute(route) || route === "income-tax") {
      return "downloads";
    }
    if (route === "notices" || route === "appeals" || route === "drc03" || route === "refund-status") {
      return "notices";
    }
    if (route === "automations") {
      return "automations";
    }
    return undefined;
  }, [route]);

  return {
    route,
    motionDirection,
    navigateToRoute,
    navigateToFilingStatus,
    navigateBackFromFilingStatus,
    navigateBackToClientSelection,
    navigateFromSidebar,
    activeSidebarRoute,
  };
}
