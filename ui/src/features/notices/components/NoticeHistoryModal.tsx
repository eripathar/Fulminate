import { useQuery } from "@tanstack/react-query";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { fetchNoticeHistory, noticeKeys } from "../api";

const display = (value: unknown) => typeof value === "object" ? JSON.stringify(value) : String(value ?? "(empty)");
type HistoryEntry = { at: string; edited_by: string; field_name: string; action: string; old_value: unknown; new_value: unknown };

function groupHistory(entries: HistoryEntry[]) {
  return entries.reduce<HistoryEntry[][]>((groups, entry) => {
    const previous = groups[groups.length - 1];
    if (previous?.[0].at === entry.at && previous[0].edited_by === entry.edited_by && previous[0].action === entry.action) previous.push(entry);
    else groups.push([entry]);
    return groups;
  }, []);
}

export function NoticeHistoryModal({ clientId, noticeKey, onClose }: { clientId: string; noticeKey: string; onClose: () => void }) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose, closeOnEscape: true });
  const query = useQuery({ queryKey: noticeKeys.history(clientId, noticeKey), queryFn: () => fetchNoticeHistory(clientId, noticeKey) });
  return (
    <div className="client-modal-backdrop notice-history-modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section ref={modalRef} className="notice-history-modal glass-panel" role="dialog" aria-modal="true" aria-labelledby="notice-history-title" tabIndex={-1}>
        <div className="glass-panel__shine" />
        <header><div><p>Edit history</p><h2 id="notice-history-title">Notice history</h2></div><button className="icon-button" type="button" aria-label="Close edit history" onClick={onClose}>×</button></header>
        <div className="notice-history-modal__body">
          {query.isLoading ? <p>Loading edit history...</p> : null}
          {query.error ? <div className="client-modal__error">Could not load history.</div> : null}
          {!query.isLoading && !query.data?.history.length ? <p>No edits recorded for this notice.</p> : null}
          {groupHistory(query.data?.history ?? []).map((entries, index) => (
            <details key={`${entries[0].at}-${entries[0].edited_by}-${index}`} open={index === 0}>
              <summary><span className="notice-history-modal__timestamp">{new Date(entries[0].at).toLocaleString("en-IN")}</span><span className="notice-history-modal__actor">Edited by {entries[0].edited_by || "User"}</span></summary>
              {entries.map((entry) => (
              <p><strong>{entry.field_name.replace(/_/g, " ")}</strong><span className="notice-history-modal__change"><span className="notice-history-modal__old">{display(entry.old_value)}</span><span aria-hidden="true">→</span><span className="notice-history-modal__new">{display(entry.new_value)}</span></span></p>
              ))}
            </details>
          ))}
        </div>
      </section>
    </div>
  );
}
