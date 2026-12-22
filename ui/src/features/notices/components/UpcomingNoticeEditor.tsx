import { useMemo, useSyncExternalStore } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { captureApplicationSession, subscribeApplicationSession } from "../../../api/appSession";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { upcomingNoticesKey, type UpcomingNoticeTarget } from "../../clients/upcomingApi";
import { fetchUpcomingNoticeForEdit } from "../api";
import { toNoticeView } from "../useNoticesPage";
import { NoticeEditor } from "./NoticeEditor";
import "../../../styles/notices.css";

function EditFeedback({ loading, onClose }: { loading: boolean; onClose: () => void }) {
  const ref = useModalAccessibility<HTMLElement>({ onClose });
  return <div className="client-modal-backdrop">
    <section ref={ref} className="glass-panel tu-edit-feedback" role="dialog" aria-modal="true" aria-label="Edit Notice" tabIndex={-1}>
      <p role="status">{loading ? "Loading saved notice…" : "The saved notice is unavailable for editing."}</p>
      <button type="button" className="ghost-button" onClick={onClose}>Close</button>
    </section>
  </div>;
}

export default function UpcomingNoticeEditor({ target, clientName, onClose }: { target: UpcomingNoticeTarget; clientName?: string; onClose: () => void }) {
  const generation = useSyncExternalStore(subscribeApplicationSession, captureApplicationSession);
  const queryClient = useQueryClient();
  const { client_id: clientId, notice_key: noticeKey } = target;
  const query = useQuery({
    queryKey: [...upcomingNoticesKey, generation, "edit", clientId, noticeKey],
    queryFn: ({ signal }) => fetchUpcomingNoticeForEdit(clientId, noticeKey, signal),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const notice = useMemo(() => query.data ? toNoticeView(query.data) : null, [query.data]);
  if (!notice || !query.data?.upcoming_binding || query.isError) return <EditFeedback loading={query.isPending} onClose={onClose} />;

  return <NoticeEditor notice={notice} clientId={clientId} clientName={clientName} upcomingBinding={query.data.upcoming_binding} onClose={onClose}
    onReload={() => query.refetch({ throwOnError: true })}
    onSaved={() => {
      void queryClient.invalidateQueries({ queryKey: ["notices", "list", clientId] });
      void queryClient.invalidateQueries({ queryKey: upcomingNoticesKey });
    }} />;
}
