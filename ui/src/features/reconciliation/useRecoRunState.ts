import { useCallback, useRef, useState } from "react";
import type { WorkflowProgress } from "../../shared/workflowProgress";
import type { PurchaseReviewState } from "./purchaseRecoRecords";
import { restoreCompatibleReviewDecisions } from "./restoreReviewDecisions";
import type { ReviewDraft } from "./components/purchase-reco/useRecoPrologueController";

export type RecoRunningState = { title: string; statusLine: string; logLines?: string[]; progress?: WorkflowProgress | null; stopDisabled?: boolean };

export function useRecoRunState() {
  const [prologueState, setPrologueState] = useState<PurchaseReviewState | null>(null);
  const [runningState, setRunningState] = useState<RecoRunningState | null>(null);
  const [isStoppingReco, setIsStoppingReco] = useState(false);
  const [restoredPhases, setRestoredPhases] = useState<ReviewDraft["phases"]>();
  const activitySequence = useRef(0);

  const startRunning = useCallback((title: string, statusLine = title) => setRunningState({ title, statusLine }), []);
  const finishRunning = useCallback(() => {
    setRunningState(null);
    setIsStoppingReco(false);
  }, []);
  const updateProgress = (message: string) => {
    const key = `native-${++activitySequence.current}`;
    const complete = /^Status: complete\r?$/m.test(message);
    setRunningState((current) => {
      if (!current) return current;
      const previous = current.progress?.activities ?? [];
      const last = previous[previous.length - 1];
      if (last?.message === message) return current;
      const activities = previous.slice(-99);
      // A new snapshot moves the running marker. Only an explicit status marks completion.
      if (last?.state === "running") activities[activities.length - 1] = { ...last, state: null };
      activities.push({ key, message, state: complete ? "completed" : "running" });
      return {
        ...current, statusLine: message, logLines: activities.map(activity => activity.message),
        progress: { activities, current: key, needs_attention: false },
      };
    });
  };
  const installReview = useCallback((prepared: PurchaseReviewState, draft?: ReviewDraft) => {
    if (!draft) {
      setRestoredPhases(undefined);
      setPrologueState(prepared);
      return [];
    }
    const restored = restoreCompatibleReviewDecisions(draft.decisions, prepared, draft.phases);
    const available = new Set<string>((prepared.review_phases ?? []).map((phase) => phase.phase_id));
    setRestoredPhases(Object.fromEntries(Object.entries(draft.phases ?? {}).filter(
      ([phase]) => available.has(phase) && !restored.resetPhases.includes(phase),
    )));
    setPrologueState(restored.reviewState);
    return restored.resetPhases;
  }, []);
  return { prologueState, setPrologueState, runningState, setRunningState, isStoppingReco, setIsStoppingReco,
    startRunning, finishRunning, updateProgress, installReview, restoredPhases };
}
