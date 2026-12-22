import { useEffect, useRef } from "react";
import { requestJson } from "../../api/client";
import {
  captureLocalServiceRequestEpoch, getLocalServiceConnectionSnapshot,
  isLocalServiceShuttingDown, subscribeLocalServiceConnection,
} from "../../api/localServiceRecovery";
import { refreshUpcomingFeed } from "../../features/clients/upcomingApi";
import { openExternalUrl } from "../../lib/native";
import { useAppStatus } from "../status/AppStatusContext";
import {
  announcementText, announcementsToShow, readDismissedIds, rememberDismissed,
  type FeedAnnouncement, type KeyValueStore,
} from "./appUpdateNoticeState";

/** Shows the public notice feed (new version and announcements) once per app launch. */
const FEED_DELAY_MS = 63_000;
const RELEASES_URL = "https://github.com/eripathar/Fulminate/releases";

type AppUpdateStatus = { update_available?: boolean; announcements?: FeedAnnouncement[] };

const browserStore: KeyValueStore = {
  getItem: (key) => window.localStorage.getItem(key),
  setItem: (key, value) => window.localStorage.setItem(key, value),
};

let feedCheckedThisLaunch = false;
let upcomingAttemptEpoch: number | undefined;

function refreshUpcomingForConnection(epoch: number) {
  if (isLocalServiceShuttingDown() || getLocalServiceConnectionSnapshot().phase !== "connected") return;
  if (epoch !== captureLocalServiceRequestEpoch() || epoch === upcomingAttemptEpoch) return;
  upcomingAttemptEpoch = epoch;
  void refreshUpcomingFeed().catch(() => undefined);
}

export function useAppUpdateNotices(upcomingUpdatesEnabled: boolean): void {
  const { pushNotification } = useAppStatus();
  const pushRef = useRef(pushNotification);
  pushRef.current = pushNotification;

  useEffect(() => {
    if (feedCheckedThisLaunch) return;
    const timer = window.setTimeout(() => {
      feedCheckedThisLaunch = true;
      void requestJson<AppUpdateStatus>("/api/app-update/status").then((status) => {
        const push = pushRef.current;
        if (status.update_available === true) {
          // Keep notifications with a View button to at most 82 characters.
          push("A new version is available!!!", {
            severity: "success",
            showEyebrow: false,
            dismissAfterMs: null,
            dedupeKey: "app-update:release",
            action: { label: "View", onClick: () => void openExternalUrl(RELEASES_URL).catch(() => undefined) },
          });
        }
        announcementsToShow(status.announcements ?? [], readDismissedIds(browserStore)).forEach((item) => {
          push(announcementText(item), {
            severity: "success",
            showEyebrow: false,
            dismissAfterMs: null,
            dedupeKey: `app-update:announcement:${item.id}`,
            onDismiss: () => rememberDismissed(browserStore, item.id),
          });
        });
      }, () => undefined);
    }, FEED_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!upcomingUpdatesEnabled) return;
    let observedEpoch = captureLocalServiceRequestEpoch();
    let timer: number | undefined;
    function onConnectionChanged() {
      if (getLocalServiceConnectionSnapshot().phase !== "connected" || isLocalServiceShuttingDown()) return;
      const epoch = captureLocalServiceRequestEpoch();
      if (epoch === observedEpoch) return;
      observedEpoch = epoch;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => refreshUpcomingForConnection(epoch), FEED_DELAY_MS);
    }
    if (upcomingAttemptEpoch !== observedEpoch) {
      const epoch = observedEpoch;
      timer = window.setTimeout(() => refreshUpcomingForConnection(epoch), FEED_DELAY_MS);
    }
    const unsubscribe = subscribeLocalServiceConnection(onConnectionChanged);
    return () => {
      window.clearTimeout(timer);
      unsubscribe();
    };
  }, [upcomingUpdatesEnabled]);
}
