import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { CheckCheck, ChevronsDown, ChevronsUp, CloudSync, Download, FileDown, FolderOpen, RefreshCw } from "lucide-react";
import { PageHeader } from "../../../shared/components/PageHeader";
import { useModuleRegistry } from "../../../app/modules/useModuleRegistry";
import type { SelectedClient } from "../../clients/records";
import { exportNotices, noticeKeys } from "../api";
import { formatNoticeTimestamp } from "../noticeFormatting";
import type { NoticeView } from "../records";
import { useNoticesPage } from "../useNoticesPage";
import { NoticeEditor } from "./NoticeEditor";
import { NoticesTable } from "./NoticesTable";
import { NoticeCardFeed } from "./NoticeCardFeed";
import { QUICK_FILTER_LABELS, type NoticeQuickFilter } from "../noticeFilters";
import { useReminderSpotlight } from "../useReminderSpotlight";
import type { SavedUpcomingNotice } from "../../clients/upcomingApi";

function downloadWorkbook(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function NoticesPage({ selectedClient, defaultDownloadDir, highlightedNotice, postStatus }: {
  selectedClient: SelectedClient;
  defaultDownloadDir: string;
  highlightedNotice?: SavedUpcomingNotice;
  postStatus: (category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "BROWSER_MODE" | "GENERAL_ERROR", message: string) => void;
}) {
  const state = useNoticesPage({ selectedClient, baseDir: defaultDownloadDir });
  useReminderSpotlight({
    noticeKey: highlightedNotice?.notice_key, notices: state.notices,
    selectedCaseId: state.selectedCaseId, select: state.setSelectedCaseId,
    hasNextPage: Boolean(state.hasNextPage), loadingMore: state.manifestQuery.isFetchingNextPage, loadMore: state.setVisibleCount,
  });
  const { hasModule } = useModuleRegistry();
  const detailedAvailable = hasModule("notices-detailed");
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<NoticeView | null>(null);
  const [exporting, setExporting] = useState(false);
  const [searchPreview, setSearchPreview] = useState("");
  const allExpanded = detailedAvailable && state.visibleNotices.length > 0 && state.visibleNotices.every((notice) => state.expanded[notice.caseId]);
  const expandLabel = allExpanded ? "Collapse all" : "Expand all";
  const unseenCount = useMemo(() => state.notices.filter((notice) => notice.viewStatus !== "seen").length, [state.notices]);

  useEffect(() => {
    setEditing(null);
  }, [state.context.gstin, state.context.gstinFolder]);

  useEffect(() => {
    if (!editing) return;
    const refreshed = state.notices.find((notice) => notice.caseId === editing.caseId);
    if (refreshed && refreshed !== editing) setEditing(refreshed);
  }, [editing, state.notices]);

  const exportVisible = async () => {
    if (!state.visibleNotices.length) return;
    setExporting(true);
    try {
      const workbook = await exportNotices({ clientId: state.context.clientId, noticeKeys: state.visibleNotices.map((notice) => notice.noticeKey) });
      downloadWorkbook(workbook, "GST_Notices_Orders.xlsx");
      postStatus("CONSO_PROGRESS", "Notice workbook exported.");
    } catch (error) {
      postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not export notices.");
    } finally {
      setExporting(false);
    }
  };

  return (
    <section className="notices-page">
      <PageHeader
        title="GST Notices & Orders"
        badge="Experimental"
        count={state.viewStatusLoading ? undefined : unseenCount}
        subtext={`Last checked: ${formatNoticeTimestamp(state.scanState?.last_checked_at ?? "")}`}
        actions={[
          <button className="pill-button" key="basic" type="button" onClick={() => void (state.syncRunning && state.syncMode === "basic" ? state.endSync() : state.startBasicSync())} disabled={state.syncRunning && state.syncMode !== "basic" || state.syncPaused}>{state.syncRunning && state.syncMode === "basic" ? "Stop" : <><CloudSync size={15} />Sync</>}</button>,
          ...(detailedAvailable ? [<button className="pill-button" key="detailed" type="button" onClick={() => void state.startSync().catch((error) => postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not start notice sync."))} disabled={state.syncRunning || state.syncPaused}><Download size={15} className={state.syncRunning && state.syncMode === "detailed" ? "notices-spin" : ""} />Detailed Sync</button>] : []),
          ...(detailedAvailable && state.syncRunning && state.syncMode === "detailed" ? [
            <button className="ghost-button" key="pause" type="button" onClick={() => void state.pauseSync()}>Pause after case</button>,
            <button className="ghost-button" key="end-sync" type="button" onClick={() => void state.endSync()}>End</button>,
          ] : []),
          ...(state.syncPaused ? [
            <button className="pill-button" key="resume" type="button" onClick={() => void state.resumeSync().catch((error) => postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not resume notice sync."))}>Resume</button>,
            <button className="ghost-button" key="end-paused" type="button" onClick={() => void state.endSync()}>End</button>,
          ] : []),
          <button className="pill-button notice-toolbar-icon" key="refresh" type="button" title="Refresh local notices" aria-label="Refresh local notices" onClick={() => void state.refresh()}><RefreshCw size={16} aria-hidden="true" /></button>,
          <button className="pill-button notice-toolbar-icon" key="folder" type="button" title="Open notices folder" aria-label="Open notices folder" onClick={() => void state.openFolder().catch((error) => postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not open notices folder."))}><FolderOpen size={16} aria-hidden="true" /></button>,
          <button className="pill-button notice-toolbar-icon" key="export" type="button" title="Export notices" aria-label="Export notices" onClick={() => void exportVisible()} disabled={exporting}><FileDown size={16} aria-hidden="true" /></button>,
          <button className="pill-button notice-toolbar-icon" key="seen" type="button" title="Mark loaded notices as seen" aria-label="Mark loaded notices as seen" onClick={() => void state.setViewStatus(state.visibleNotices.map((notice) => notice.noticeKey), true).catch((error) => postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not update notice view status."))}><CheckCheck size={16} aria-hidden="true" /></button>,
          ...(detailedAvailable ? [<button className="pill-button notice-toolbar-icon" key="expand" type="button" title={expandLabel} aria-label={expandLabel} onClick={() => state.setExpanded(Object.fromEntries(state.visibleNotices.map((notice) => [notice.caseId, !allExpanded])))}>{allExpanded ? <ChevronsUp size={16} aria-hidden="true" /> : <ChevronsDown size={16} aria-hidden="true" />}</button>] : []),
        ]}
        search={{ placeholder: "Search...", value: searchPreview, onChange: (event) => setSearchPreview(event.target.value), disabled: true, unavailableDescription: "Notice search is coming soon." }}
        filters={(Object.keys(QUICK_FILTER_LABELS) as NoticeQuickFilter[]).map((filter) => ({ label: QUICK_FILTER_LABELS[filter], count: state.filterCounts[filter], active: state.quickFilter === filter, className: `page-header__filter--${filter}`, onClick: () => { state.setQuickFilter(filter); state.setVisibleCount(20); } }))}
        rowTwoEnd={<div className="page-header__scope" role="group" aria-label="Show notices for">
          <button type="button" className="page-header__scope-button--active" aria-pressed>Client</button>
          <button type="button" disabled title="All notices coming soon">All</button>
        </div>}
      />
      {state.syncMessage ? <div className="notices-banner notices-banner--working">{state.syncMessage}</div> : null}
      {state.syncError ? <div className="notices-banner notices-banner--error">{state.syncError}</div> : null}
      {state.scanState?.last_scan_status && state.scanState.last_scan_status !== "complete" ? <div className="notices-banner notices-banner--warning">Only the first five portal pages were checked, or the latest scan was partial. Existing notices were preserved.</div> : null}
      {state.manifestQuery.isLoading ? <div className="notices-empty">Loading local notices...</div> : null}
      {state.manifestQuery.error ? <div className="notices-empty notices-empty--error">{state.manifestQuery.error instanceof Error ? state.manifestQuery.error.message : "Could not load notices."}</div> : null}
      {!state.manifestQuery.isLoading && !state.manifestQuery.error && !state.notices.length ? <div className="notices-empty"><h2>No notices found</h2><p>{detailedAvailable ? "Use Sync to check the portal, or Detailed Sync to download notice details." : "Use Sync to check the portal for notices."}</p></div> : null}
      {state.notices.length ? (
        <>
          {!state.filteredNotices.length ? <div className="notices-empty notices-empty--filter"><p>No notices match this filter.</p></div> : null}
          {state.filteredNotices.length ? (
            <>
              <NoticesTable
                notices={state.visibleNotices}
                clientName={selectedClient.name}
                overlays={state.overlays}
                expanded={state.expanded}
                selectedCaseId={state.selectedCaseId}
                sort={state.sort}
                context={state.context}
                detailedAvailable={detailedAvailable}
                onSelect={state.setSelectedCaseId}
                onToggle={state.toggleExpanded}
                onSort={state.toggleSort}
                onEdit={setEditing}
                onViewStatusToggle={(caseId, seen) => void state.setViewStatus([caseId], seen).catch((error) => postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not update notice view status."))}
              />
              <NoticeCardFeed
                notices={state.visibleNotices}
                clientName={selectedClient.name}
                overlays={state.overlays}
                onEdit={setEditing}
                onViewStatusToggle={(caseId, seen) => void state.setViewStatus([caseId], seen).catch((error) => postStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Could not update notice view status."))}
              />
              {state.hasNextPage ? <button className="notices-load-more" type="button" onClick={() => state.setVisibleCount(20)}>Load next 20 ({Math.max(0, state.totalCount - state.visibleNotices.length)} remaining)</button> : null}
            </>
          ) : null}
        </>
      ) : null}
      {editing ? (
        <NoticeEditor key={editing.noticeKey} notice={editing} clientId={state.context.clientId} clientName={selectedClient.name}
          onReload={() => queryClient.invalidateQueries({ queryKey: ["notices", "list", state.context.clientId] })}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            state.patchMutation({ ...saved, notices: [saved.notice] });
            postStatus("CONSO_PROGRESS", "Notice changes saved.");
          }}
        />
      ) : null}
    </section>
  );
}
