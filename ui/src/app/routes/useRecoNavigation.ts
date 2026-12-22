import { useCallback, useState } from "react";
import type { RecoKind } from "../../features/reconciliation/records";
import type { MotionDirection, RouteKey } from "./routeState";

type NavigateToRoute = (route: RouteKey, direction?: MotionDirection) => void;

export function useRecoNavigation(navigateToRoute: NavigateToRoute) {
  const [activeBooksRecoKind, setActiveBooksRecoKind] = useState<RecoKind>("purchase_vs_2b");

  const navigateToReco = useCallback((kind: RecoKind) => {
    if (kind === "gstr1_vs_3b") {
      navigateToRoute("reco-1-3b", "forward");
      return;
    }
    if (kind === "outward_vs_ewb_einv") {
      navigateToRoute("reco-ewb-einv", "forward");
      return;
    }
    if (kind === "gstr8a_vs_2b") {
      navigateToRoute("reco-8a-2b", "forward");
      return;
    }
    if (kind === "purchase_vs_2b" || kind === "sales_vs_gstr1" || kind === "random_reco") {
      setActiveBooksRecoKind(kind);
      navigateToRoute("reco-2b-books", "forward");
      return;
    }
    navigateToRoute("reco-3b-2b", "forward");
  }, [navigateToRoute]);

  return { activeBooksRecoKind, navigateToReco };
}
