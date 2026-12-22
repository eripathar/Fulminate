import { driver } from "driver.js";
import "driver.js/dist/driver.css";
import { useEffect, useRef } from "react";
import { cueTarget, prefersReducedMotion } from "../../shared/utils/spotlightCue";

// Each page holds 20 notices, so this looks through at most the first 220.
const MAX_EXTRA_PAGES_TO_FIND_NOTICE = 10;
const OVERLAY_OPACITY = 0.64;
const STAGE_PADDING = 5;
const STAGE_RADIUS = 7;

type ReminderSpotlightOptions = {
  noticeKey?: string;
  notices: readonly { noticeKey: string }[];
  selectedCaseId: string;
  select: (noticeKey: string) => void;
  hasNextPage: boolean;
  loadingMore: boolean;
  loadMore: () => void;
};

/** The table on wide screens or the card on narrow screens, whichever is showing. */
function visibleNotice(noticeKey: string) {
  return [
    document.querySelector(".notices-table-wrap .notice-row--selected"),
    document.querySelector(`.notice-card-feed [data-notice-key="${CSS.escape(noticeKey)}"]`),
  ].find((element): element is Element => Boolean(element?.getClientRects().length));
}

/** Dim the page around one element until the user clicks anywhere or presses Escape. */
function spotlight(element: Element) {
  const reduced = prefersReducedMotion();
  const interaction = new AbortController();
  let stopCue: (() => void) | undefined;
  const overlay = driver({
    animate: !reduced,
    smoothScroll: !reduced,
    overlayOpacity: OVERLAY_OPACITY,
    stagePadding: STAGE_PADDING,
    stageRadius: STAGE_RADIUS,
    onDestroyed: () => {
      interaction.abort();
      stopCue?.();
    },
  });
  const close = () => { if (overlay.isActive()) overlay.destroy(); };
  // Using the notice itself (for example, its Edit button) also ends the spotlight.
  element.addEventListener("click", close, { capture: true, signal: interaction.signal });
  overlay.highlight({ element, onHighlighted: (target) => { if (target) stopCue = cueTarget(target); } });
  return close;
}

/** Find the notice a reminder opened, select it, and spotlight it once. */
export function useReminderSpotlight({
  noticeKey, notices, selectedCaseId, select, hasNextPage, loadingMore, loadMore,
}: ReminderSpotlightOptions) {
  const shownFor = useRef("");
  const search = useRef({ noticeKey: "", pages: 0 });
  const close = useRef<(() => void) | undefined>(undefined);
  const found = Boolean(noticeKey) && notices.some((notice) => notice.noticeKey === noticeKey);

  useEffect(() => {
    if (!noticeKey || shownFor.current === noticeKey) return;
    if (search.current.noticeKey !== noticeKey) search.current = { noticeKey, pages: 0 };
    if (!found) {
      if (hasNextPage && !loadingMore && search.current.pages < MAX_EXTRA_PAGES_TO_FIND_NOTICE) {
        search.current.pages += 1;
        loadMore();
      }
      return;
    }
    if (selectedCaseId !== noticeKey) {
      select(noticeKey);
      return;
    }
    shownFor.current = noticeKey;
    const element = visibleNotice(noticeKey);
    if (element) close.current = spotlight(element);
  }, [found, hasNextPage, loadMore, loadingMore, noticeKey, select, selectedCaseId]);

  useEffect(() => () => close.current?.(), []);
}
