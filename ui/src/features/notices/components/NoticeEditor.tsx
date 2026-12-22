import { useState, type ComponentProps } from "react";
import { saveNoticeEffectiveFields } from "../api";
import type { NoticeView } from "../records";
import { NoticeEditModal } from "./NoticeEditModal";
import { NoticeHistoryModal } from "./NoticeHistoryModal";

type SaveArgs = Parameters<ComponentProps<typeof NoticeEditModal>["onSave"]>[0];
type SaveResult = Awaited<ReturnType<typeof saveNoticeEffectiveFields>>;

export function NoticeEditor({ notice, clientId, clientName, upcomingBinding, onClose, onReload, onSaved }: {
  notice: NoticeView;
  clientId: string;
  clientName?: string;
  upcomingBinding?: string;
  onClose: () => void;
  onReload: () => Promise<unknown>;
  onSaved: (saved: SaveResult) => void;
}) {
  const [historyOpen, setHistoryOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [reloadVersion, setReloadVersion] = useState(0);

  async function save({ editedBy, updates }: SaveArgs) {
    setSaving(true);
    setError("");
    setConflict(false);
    try {
      const result = await saveNoticeEffectiveFields(notice.noticeKey, {
        clientId, expectedEditRevision: notice.editRevision, editedBy, upcomingBinding,
        updates: Object.fromEntries(Object.entries(updates)),
      });
      onSaved(result);
      onClose();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : "Could not save notice changes.";
      setError(message);
      setConflict(message.includes("changed after it was opened"));
    } finally {
      setSaving(false);
    }
  }

  async function reload() {
    try {
      await onReload();
      setConflict(false);
      setError("");
      setReloadVersion((version) => version + 1);
    } catch {
      setError("Could not reload the saved notice.");
    }
  }

  return <>
    <NoticeEditModal notice={notice} clientName={clientName} overrides={undefined} saving={saving} error={error} conflict={conflict}
      reloadVersion={reloadVersion} onReload={() => void reload()} onClose={onClose}
      onHistory={() => setHistoryOpen(true)} onSave={(args) => void save(args)} />
    {historyOpen && <NoticeHistoryModal clientId={clientId} noticeKey={notice.noticeKey} onClose={() => setHistoryOpen(false)} />}
  </>;
}
