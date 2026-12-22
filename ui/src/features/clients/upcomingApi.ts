import { requestJson } from "../../api/client";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { appQueryClient } from "../../app/query/queryClient";
import { useEffect, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { captureApplicationSession, subscribeApplicationSession } from "../../api/appSession";
import { subscribeRuntimeChanges } from "../../api/runtimeChangeStream";

export type PublicUpcomingEvent = {
  id: string;
  title: string;
  date: string;
  message: string;
  kind: "public";
};

type UpcomingResponse = { events: PublicUpcomingEvent[] };
export type PrivateUpcomingEvent = {
  id: string;
  title: string;
  date: string | null;
  kind: "notice_due" | "notice_followup" | "notice_unread";
  client_id: string;
  client_name: string;
  notice_key: string;
  notice_type?: string | null;
  due_on?: string | null;
  status?: string | null;
  assigned_to?: string | null;
  follow_up?: string | null;
  editable?: boolean;
};

type UpcomingNoticesResponse = {
  events: PrivateUpcomingEvent[];
  client_status: { client_id: string; unread_count: number | null }[];
};

export type UpcomingNoticeTarget = Pick<PrivateUpcomingEvent, "client_id" | "notice_key">;

export type SavedUpcomingNotice = {
  notice_key: string;
  notice_type: string | null;
  issued_on: string | null;
  status: string | null;
  view_status: "new" | "updated" | "seen";
  due_on: string | null;
  follow_up: string | null;
  follow_up_on: string | null;
};

export const publicUpcomingKey = ["upcoming", "public"] as const;
export const upcomingNoticesKey = ["notices", "upcoming"] as const;

const privateQueryOptions = {
  retry: false,
  staleTime: 0,
  gcTime: 0,
  refetchOnMount: "always",
  refetchOnWindowFocus: "always",
  refetchOnReconnect: "always",
} as const;

export function useUpcomingNotices(enabled: boolean) {
  const generation = useSyncExternalStore(subscribeApplicationSession, captureApplicationSession);
  const query = useQuery({
    ...privateQueryOptions,
    queryKey: [...upcomingNoticesKey, generation, "batch"],
    queryFn: ({ signal }) => requestJson<UpcomingNoticesResponse>("/api/notices/upcoming", { signal }),
    enabled,
  });
  return {
    data: enabled && query.isSuccess && query.fetchStatus === "idle" ? query.data : undefined,
    pending: enabled && (query.fetchStatus === "fetching" || (query.isPending && !query.isPaused)),
  };
}

export function useUpcomingAccessChanges(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    return subscribeRuntimeChanges(() => {
      void appQueryClient.resetQueries({ queryKey: upcomingNoticesKey });
    }, "client-access");
  }, [enabled]);
}

export function useSavedUpcomingNotice(event: UpcomingNoticeTarget) {
  const generation = useSyncExternalStore(subscribeApplicationSession, captureApplicationSession);
  const query = useQuery({
    ...privateQueryOptions,
    queryKey: [...upcomingNoticesKey, generation, "saved", event.client_id, event.notice_key],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ client_id: event.client_id, notice_key: event.notice_key });
      return requestJson<SavedUpcomingNotice>(`/api/notices/upcoming/saved?${params}`, { signal });
    },
  });
  return {
    data: query.isSuccess && query.fetchStatus === "idle" ? query.data : undefined,
    lastVerified: query.isSuccess ? query.data : undefined,
    failed: query.isError,
  };
}

export function useUpcomingClientNotices(clientId: string, noticeKey: string | undefined, cursor: string) {
  const generation = useSyncExternalStore(subscribeApplicationSession, captureApplicationSession);
  const query = useQuery({
    ...privateQueryOptions,
    queryKey: [...upcomingNoticesKey, generation, "client", clientId, noticeKey, cursor],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ client_id: clientId });
      if (cursor) params.set("cursor", cursor);
      if (noticeKey) params.set("notice_key", noticeKey);
      return requestJson<{
        notices: SavedUpcomingNotice[];
        selected: SavedUpcomingNotice | null;
        next_cursor: string;
      }>(`/api/notices/upcoming/client?${params}`, { signal });
    },
  });
  return {
    data: query.isSuccess && query.fetchStatus === "idle" ? query.data : undefined,
    pending: query.fetchStatus === "fetching",
    error: query.error,
  };
}

export function readUpcomingFeed(signal: AbortSignal) {
  return requestJson<UpcomingResponse>("/api/upcoming", { signal });
}

export async function refreshUpcomingFeed() {
  if (isRemoteBrowser()) return;
  await requestJson<UpcomingResponse>("/api/upcoming?refresh=true");
  await appQueryClient.invalidateQueries({ queryKey: publicUpcomingKey });
}
