import { useRef, useState } from "react";
import type { PurchaseReviewState } from "../purchaseRecoRecords";
import type { RecoRunResult } from "../records";
import { useRecoRunState } from "../useRecoRunState";
import type { ReviewDraft } from "../components/purchase-reco/useRecoPrologueController";
import { message, request, stop } from "./native";

type PreparedReview = { requires_input: boolean; review: PurchaseReviewState };

export function useStandalonePurchaseRun() {
  const flow = useRecoRunState();
  const active = useRef(false);
  const stopRequested = useRef(false);
  const [result, setResult] = useState<RecoRunResult | null>(null);
  const [error, setError] = useState("");

  async function execute(action: () => Promise<void>) {
    if (active.current) return false;
    active.current = true;
    stopRequested.current = false;
    setError("");
    try {
      await action();
      return true;
    } catch (cause) {
      setError(message(cause));
      return false;
    } finally {
      active.current = false;
      flow.finishRunning();
    }
  }

  async function run(data: object, prepared: PurchaseReviewState, approved?: PurchaseReviewState) {
    flow.startRunning("Running reconciliation");
    try {
      const output = await request<RecoRunResult>("run", {
        ...data, session_id: prepared.review_session_id, review: approved,
      }, flow.updateProgress);
      setResult(output);
    } finally {
      flow.setPrologueState(null);
    }
  }

  async function prepare(data: object, draft?: ReviewDraft, onPrepared?: () => void) {
    flow.startRunning("Preparing reconciliation");
    const prepared = await request<PreparedReview>("prepare", data, flow.updateProgress);
    onPrepared?.();
    if (!prepared.requires_input) {
      flow.setPrologueState(null);
      if (!stopRequested.current) await run(data, prepared.review);
      return;
    }
    flow.installReview(prepared.review, draft);
  }

  async function stopRunning() {
    if (stopRequested.current) return;
    stopRequested.current = true;
    flow.setIsStoppingReco(true);
    try {
      await stop();
    } catch (cause) {
      stopRequested.current = false;
      flow.setIsStoppingReco(false);
      setError(message(cause));
    }
  }

  return { ...flow, result, setResult, error, setError, execute, prepare, run, stopRunning };
}
