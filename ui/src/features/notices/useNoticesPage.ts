import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  endNoticeSync, fetchNotices, fetchNoticeSync, noticeKeys, openNoticesFolder,
  pauseNoticeSync, resumeNoticeSync, setNoticeViewStatus, startNoticeSync,
} from "./api";
import type { CanonicalNoticePage, CanonicalNoticeSummary, NoticeClientContext, NoticeView } from "./records";
import type { NoticeQuickFilter } from "./noticeFilters";
import type { NoticeSort, NoticeSortKey } from "./noticeSorting";
import { upcomingNoticesKey } from "../clients/upcomingApi";

const text = (value: unknown) => String(value ?? "");

export function toNoticeView(item: CanonicalNoticeSummary, gstin = ""): NoticeView {
  const values = item.effective_fields;
  const business = item.business_fields;
  const due = (values.dueDate ?? { kind: "unclear" }) as NoticeView["dueValue"];
  return {
    noticeKey: item.notice_key, portalNoticeId: business.notice_id ?? item.portal_notice_id, viewStatus: business.notice_status,
    editRevision: item.edit_revision, dueValue: due, portalChanges: item.portal_changes,
    identityKind: item.identity_kind, identityConflict: item.identity_conflict,
    gstin, caseId: item.notice_key, baseNoticeType: text(business.type),
    baseDescription: text(business.description), basePeriod: text(business.period),
    baseIssueDate: text(business.issued_on), baseDueDate: text(business.due_on === "not_applicable" ? "" : business.due_on),
    baseStatusMode: text(values.status_mode) as NoticeView["baseStatusMode"], baseCustomStatus: text(values.custom_status),
    baseFollowUpType: text(values.follow_up_type) as NoticeView["baseFollowUpType"],
    baseFollowUpCustomText: text(values.follow_up_custom_text), baseFollowUpDueDate: text(values.follow_up_due_date),
    baseAssignedTo: text(values.assigned_to), baseNotes: text(values.notes), legacyStatus: "", legacyTimeline: "",
    docketType: "full", caseDirectoryRelativePath: "", metadata: {}, sourceEntries: [], tabs: [], fileAttachments: [],
    portalSchema: {}, detailsDownloaded: item.details_status === "downloaded",
    captureStatus: item.capture_status, captureWarnings: item.capture_warnings,
  };
}

const backendSort = (sort: NoticeSort) => {
  const mapping: Partial<Record<NoticeSortKey, string>> = { caseId: "portal_notice_id" };
  return { sort: sort ? mapping[sort.key] ?? sort.key : "portal_order", direction: sort ? (sort.ascending ? "asc" : "desc") : "asc" };
};

export function useNoticesPage({ selectedClient, baseDir }: NoticeClientContext) {
  const queryClient = useQueryClient();
  const clientId = selectedClient.clientId;
  const gstin = text(selectedClient.gstin).replace(/\s+/g, "").toUpperCase();
  const gstinFolder = selectedClient.gstinFolder || gstin;
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [selectedCaseId, setSelectedCaseId] = useState("");
  const [sort, setSort] = useState<NoticeSort>(null);
  const [quickFilter, setQuickFilter] = useState<NoticeQuickFilter>("all");
  const [syncJobId, setSyncJobId] = useState("");
  const [syncMessage, setSyncMessage] = useState("");
  const [syncError, setSyncError] = useState("");
  const [syncMode, setSyncMode] = useState<"basic" | "detailed">("detailed");
  const [syncStatus, setSyncStatus] = useState("");
  const ordering = backendSort(sort);
  const listQuery = useInfiniteQuery({
    queryKey: noticeKeys.list(clientId, quickFilter, ordering.sort, ordering.direction),
    queryFn: ({ pageParam }) => fetchNotices(clientId, { cursor: pageParam, filter: quickFilter, ...ordering }),
    initialPageParam: "",
    getNextPageParam: (last) => last.next_cursor || undefined,
    enabled: Boolean(clientId),
  });
  const pages = listQuery.data?.pages ?? [];
  const latest = pages.length ? pages[pages.length - 1] : undefined;
  const notices = useMemo(() => (listQuery.data?.pages ?? []).flatMap((page) => page.notices.map((item) => toNoticeView(item, gstin))), [gstin, listQuery.data]);
  const filterCounts = (listQuery.data?.pages[0]?.aggregate_counts ?? {}) as Record<NoticeQuickFilter, number>;
  const refresh = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["notices", "list", clientId] }),
      queryClient.invalidateQueries({ queryKey: upcomingNoticesKey }),
    ]);
  }, [clientId, queryClient]);

  useEffect(() => {
    setExpanded({}); setSelectedCaseId(""); setSort(null); setQuickFilter("all");
    setSyncJobId(""); setSyncMessage(""); setSyncError(""); setSyncStatus("");
  }, [clientId]);

  useEffect(() => {
    if (!syncJobId) return;
    let cancelled = false;
    const poll = async () => {
      try {
        const job = await fetchNoticeSync(syncJobId);
        if (cancelled) return;
        setSyncMode(job.mode); setSyncStatus(job.status);
        setSyncMessage(job.last_message || "Synchronizing notices...");
        if (job.status === "done") {
          setSyncJobId(""); setSyncStatus("");
          await refresh();
        } else if (["error", "ended", "stopped"].includes(job.status)) {
          setSyncJobId(""); setSyncStatus(""); setSyncError(job.status === "error" ? (job.last_message || "Notice synchronization failed.") : "Notice synchronization ended safely.");
          await refresh();
        }
      } catch (error) {
        if (!cancelled) { setSyncJobId(""); setSyncError(error instanceof Error ? error.message : "Could not refresh sync progress."); }
      }
    };
    void poll(); const timer = window.setInterval(() => void poll(), 1200);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [refresh, syncJobId]);

  const patchNotice = useCallback((replacement: CanonicalNoticeSummary) => {
    queryClient.setQueriesData<{ pages: CanonicalNoticePage[]; pageParams: unknown[] }>(
      { queryKey: ["notices", "list", clientId] },
      (current) => current ? { ...current, pages: current.pages.map((page) => ({ ...page, notices: page.notices.map((notice) => notice.notice_key === replacement.notice_key ? replacement : notice) })) } : current,
    );
    void queryClient.invalidateQueries({ queryKey: upcomingNoticesKey });
  }, [clientId, queryClient]);
  const patchMutation = useCallback((result: { notices: CanonicalNoticeSummary[]; aggregate_counts: Record<string, number>; store_revision: number; discovery_revision: number }) => {
    const replacements = new Map(result.notices.map((notice) => [notice.notice_key, notice]));
    queryClient.setQueriesData<{ pages: CanonicalNoticePage[]; pageParams: unknown[] }>({ queryKey: ["notices", "list", clientId] }, (current) => current ? {
      ...current, pages: current.pages.map((page) => ({ ...page, store_revision: result.store_revision, discovery_revision: result.discovery_revision, aggregate_counts: result.aggregate_counts, notices: page.notices.map((notice) => replacements.get(notice.notice_key) ?? notice) })),
    } : current);
    void queryClient.invalidateQueries({ queryKey: upcomingNoticesKey });
  }, [clientId, queryClient]);
  const startBasicSync = useCallback(async () => {
    setSyncError(""); setSyncMessage("Starting basic notice sync...");
    try {
      const started = await startNoticeSync({ clientId, sessionId: selectedClient.sessionId, mode: "basic" });
      setSyncMode("basic"); setSyncStatus("running"); setSyncJobId(started.job_id);
    } catch (error) { setSyncError(error instanceof Error ? error.message : "Basic notice sync failed."); }
  }, [clientId, selectedClient.sessionId]);
  const setViewStatus = useCallback(async (keys: string[], seen: boolean) => {
    if (!keys.length) return;
    patchMutation(await setNoticeViewStatus({ clientId, noticeKeys: keys, seen }));
  }, [clientId, patchMutation]);
  const startSync = useCallback(async () => {
    setSyncError(""); setSyncMessage("Starting Basic phase before detailed capture...");
    const started = await startNoticeSync({ clientId, sessionId: selectedClient.sessionId, mode: "detailed" }); setSyncMode("detailed"); setSyncStatus("running"); setSyncJobId(started.job_id);
  }, [clientId, selectedClient.sessionId]);
  const pauseSync = useCallback(async () => { if (syncJobId) await pauseNoticeSync(syncJobId); }, [syncJobId]);
  const endSync = useCallback(async () => { if (syncJobId) await endNoticeSync(syncJobId); }, [syncJobId]);
  const resumeSync = useCallback(async () => { if (syncJobId) await resumeNoticeSync(syncJobId, { clientId, sessionId: selectedClient.sessionId }); }, [clientId, selectedClient.sessionId, syncJobId]);
  const toggleSort = (key: NoticeSortKey) => setSort((current) => current?.key === key ? { key, ascending: !current.ascending } : { key, ascending: true });
  const toggleExpanded = (key: string) => { setSelectedCaseId(key); setExpanded((current) => ({ ...current, [key]: !current[key] })); };

  return {
    context: { selectedClient, clientId, gstin, gstinFolder, baseDir }, manifestQuery: listQuery,
    notices, filteredNotices: notices, visibleNotices: notices, visibleCount: notices.length, overlays: {},
    setVisibleCount: (_value?: unknown) => { if (listQuery.hasNextPage) void listQuery.fetchNextPage(); },
    quickFilter, setQuickFilter, filterCounts, viewStatusLoading: listQuery.isLoading,
    expanded, setExpanded, selectedCaseId, setSelectedCaseId, sort, toggleSort, toggleExpanded,
    refresh, patchNotice, patchMutation, startSync, startBasicSync, pauseSync, endSync, resumeSync, setViewStatus,
    syncRunning: Boolean(syncJobId) && syncStatus === "running", syncPaused: Boolean(syncJobId) && syncStatus === "paused", syncMode, syncMessage, syncError, scanState: latest?.scan_state,
    hasNextPage: listQuery.hasNextPage, totalCount: latest?.total_count ?? 0,
    openFolder: () => openNoticesFolder(clientId),
  };
}
