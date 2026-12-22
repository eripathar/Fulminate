import "../../styles/portal-cases.css";
import "../../styles/notices.css";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { Download, Eye, History, Pencil, RefreshCw } from "lucide-react";
import { requestBlob, requestJson } from "../../api/client";
import { PortalCasesTable, type PortalCaseColumn } from "../../shared/components/portal-cases/PortalCasesTable";
import { PortalReadBadge } from "../../shared/components/portal-cases/PortalReadBadge";
import { PortalStatusCell } from "../../shared/components/portal-cases/PortalStatusCell";
import { formatPortalApplicationDate, formatPortalApplicationPeriod } from "../../shared/components/portal-cases/portalCaseFormatting";
import { PageHeader } from "../../shared/components/PageHeader";
import type { SelectedClient } from "../clients/records";

type ApplicationType = "appeal" | "drc03";
type ApplicationPortal = { form_no: string; description: string; filing_date: string; portal_status: string };
type ApplicationLocal = { period: string; due_date: string; workflow_status: string; follow_up: string; assigned_to: string; notes: string };
type Row = { arn_rfn: string; portal: ApplicationPortal; local: ApplicationLocal; read_at: string | null; edit_revision: number };
type Page = { rows: Row[]; counts: Record<string, number>; months: Record<string, { scan_status: string; coverage: string; checked_at: string }> };
type LoadedPage = { queryKey: string; data: Page };
type EditorSnapshot = { contextKey: string; clientId: string; kind: ApplicationType; row: Row };
type HistorySnapshot = { contextKey: string; data: Array<Record<string, string>> };
const filters = [["all", "All"], ["submitted", "Submitted"], ["admitted", "Admitted"], ["order_passed", "Order Passed"]] as const;
const label = (kind: ApplicationType) => kind === "appeal" ? "Appeals" : "DRC-03";
const contextOf = (clientId: string, kind: ApplicationType) => `${clientId}:${kind}`;
const readKey = (clientId: string, kind: ApplicationType, arnRfn: string) => `${contextOf(clientId, kind)}:${arnRfn}`;
function download(blob: Blob, name: string) { const url = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = url; link.download = name; link.click(); URL.revokeObjectURL(url); }

function ApplicationsTable({ rows, clientId, kind, pending, onReadToggle, onEdit }: { rows: Row[]; clientId: string; kind: ApplicationType; pending: Record<string, string>; onReadToggle: (row: Row, read: boolean) => void; onEdit: (row: Row) => void }) {
  const columns: PortalCaseColumn<Row>[] = [
    { key: "id", header: "ARN / RFN", headerClassName: "portal-cases-table__identity", cellClassName: "portal-cases-table__identity", render: (row) => <><span className="u-mono-code">{row.arn_rfn}</span><PortalReadBadge read={Boolean(row.read_at)} pending={Boolean(pending[readKey(clientId, kind, row.arn_rfn)])} onToggle={() => onReadToggle(row, !row.read_at)} /></> },
    { key: "form", header: "Form No.", render: (row) => row.portal.form_no || "—" },
    { key: "description", header: "Form Description", headerClassName: "portal-cases-table__description portal-cases-priority-low", cellClassName: "portal-cases-table__description portal-cases-priority-low", render: (row) => <span>{row.portal.description || "—"}</span> },
    { key: "filing", header: "Date of Filing", headerClassName: "portal-cases-table__date", cellClassName: "portal-cases-table__date", render: (row) => formatPortalApplicationDate(row.portal.filing_date) },
    { key: "period", header: "Period", headerClassName: "portal-cases-table__period", cellClassName: "portal-cases-table__period", render: (row) => formatPortalApplicationPeriod(row.local.period) },
    { key: "due", header: "Due Date", headerClassName: "portal-cases-table__date", cellClassName: "portal-cases-table__date", render: (row) => formatPortalApplicationDate(row.local.due_date) },
    { key: "status", header: "Status", headerAlignment: "center", render: (row) => <PortalStatusCell primary={row.portal.portal_status || "—"} secondary={row.local.workflow_status || row.local.follow_up || undefined} /> },
    { key: "assigned", header: "Assigned To", headerClassName: "portal-cases-priority-low", cellClassName: "portal-cases-priority-low", render: (row) => row.local.assigned_to || "—" },
    { key: "notes", header: "Notes / Comments", headerClassName: "portal-cases-priority-low", cellClassName: "portal-cases-priority-low", render: (row) => row.local.notes || "—" },
  ];
  return <PortalCasesTable rows={rows} columns={columns} rowKey={(row) => row.arn_rfn} renderActionHeader={() => "Action"} renderActionCell={(row) => <button className="portal-case-edit" type="button" onClick={() => onEdit(row)}><Pencil size={14} /> Edit</button>} />;
}

export default function AppealsModule({ selectedClient, postStatus, defaultType = "appeal" }: { selectedClient: SelectedClient; postStatus: (category: "CONSO_PROGRESS" | "GENERAL_ERROR", message: string) => void; defaultType?: ApplicationType }) {
  const [kind, setKind] = useState<ApplicationType>(defaultType); const [filter, setFilter] = useState("all"); const [search, setSearch] = useState("");
  const [page, setPage] = useState<LoadedPage | null>(null); const [error, setError] = useState(""); const [editing, setEditing] = useState<EditorSnapshot | null>(null); const [history, setHistory] = useState<HistorySnapshot | null>(null);
  const [periodPicker, setPeriodPicker] = useState(false); const [chosenMonths, setChosenMonths] = useState<Set<string>>(() => new Set()); const [pendingReads, setPendingReads] = useState<Record<string, string>>({});
  const contextKey = contextOf(selectedClient.clientId, kind); const queryKey = `${contextKey}:${filter}:${search}`;
  const currentContext = useRef(contextKey); const currentQuery = useRef(queryKey); const requestId = useRef(0); const pendingRef = useRef<Record<string, string>>({}); const operationId = useRef(0);
  currentContext.current = contextKey; currentQuery.current = queryKey;
  const visiblePage = page?.queryKey === queryKey ? page.data : null;
  const load = useCallback(async (target: { contextKey: string; queryKey: string; clientId: string; kind: ApplicationType; filter: string; search: string }) => {
    const id = ++requestId.current;
    try {
      if (currentQuery.current === target.queryKey) setError("");
      const data = await requestJson<Page>(`/api/appeals?${new URLSearchParams({ client_id: target.clientId, application_type: target.kind, filter: target.filter, search: target.search })}`);
      if (id === requestId.current && currentQuery.current === target.queryKey) setPage({ queryKey: target.queryKey, data });
    } catch (cause) {
      if (id === requestId.current && currentQuery.current === target.queryKey) setError(cause instanceof Error ? cause.message : "Could not load application status data.");
    }
  }, []);
  const target = { contextKey, queryKey, clientId: selectedClient.clientId, kind, filter, search };
  useEffect(() => { setKind(defaultType); }, [defaultType]);
  useEffect(() => { void load(target); return () => { requestId.current += 1; }; }, [load, target.contextKey, target.queryKey]);
  useEffect(() => { setEditing(null); setHistory(null); setPeriodPicker(false); setChosenMonths(new Set()); setError(""); }, [contextKey]);
  const releaseReads = (keys: string[], token: string) => {
    const next = { ...pendingRef.current }; keys.forEach((key) => { if (next[key] === token) delete next[key]; }); pendingRef.current = next; setPendingReads(next);
  };
  const setRead = async (rows: Row[], read: boolean) => {
    if (!rows.length) return;
    const captured = { ...target }; const keys = rows.map((row) => readKey(captured.clientId, captured.kind, row.arn_rfn)); const markAll = rows.length > 1;
    const hasContextPending = Object.keys(pendingRef.current).some((key) => key.startsWith(`${captured.contextKey}:`));
    if (markAll ? hasContextPending : keys.some((key) => pendingRef.current[key])) return;
    const token = `${++operationId.current}`; const next = { ...pendingRef.current }; keys.forEach((key) => { next[key] = token; }); pendingRef.current = next; setPendingReads(next);
    try {
      await requestJson(`/api/appeals/${captured.kind}/read`, { method: "PATCH", body: JSON.stringify({ client_id: captured.clientId, arn_rfns: rows.map((row) => row.arn_rfn), read }) });
      if (currentQuery.current === captured.queryKey) await load(captured);
    } catch (cause) { if (currentContext.current === captured.contextKey) postStatus("GENERAL_ERROR", cause instanceof Error ? cause.message : "Could not update application read state."); }
    finally { releaseReads(keys, token); }
  };
  const startSync = async (months: string[]) => { const captured = { ...target, sessionId: selectedClient.sessionId ?? "" }; try { const result = await requestJson<{ status: string; message?: string; job_id?: string }>("/api/appeals/sync", { method: "POST", body: JSON.stringify({ client_id: captured.clientId, session_id: captured.sessionId, application_type: captured.kind, months }) }); if (currentContext.current === captured.contextKey) postStatus("CONSO_PROGRESS", result.message || (result.job_id ? "Application status check started." : "Select periods in the Appeals matrix, then Download to begin.")); } catch (cause) { if (currentContext.current === captured.contextKey) postStatus("GENERAL_ERROR", cause instanceof Error ? cause.message : "Could not start application status check."); } };
  const exportRows = async () => { const captured = { ...target }; try { const blob = await requestBlob(`/api/appeals/${captured.kind}/export?${new URLSearchParams({ client_id: captured.clientId, filter: captured.filter, search: captured.search })}`); if (currentQuery.current === captured.queryKey) download(blob, `${captured.kind}.xlsx`); } catch (cause) { if (currentContext.current === captured.contextKey) postStatus("GENERAL_ERROR", cause instanceof Error ? cause.message : "Could not export applications."); } };
  const openHistory = async (snapshot: EditorSnapshot) => { try { const result = await requestJson<{ history: Array<Record<string, string>> }>(`/api/appeals/${snapshot.kind}/${encodeURIComponent(snapshot.row.arn_rfn)}/history?client_id=${encodeURIComponent(snapshot.clientId)}`); if (currentContext.current === snapshot.contextKey) setHistory({ contextKey: snapshot.contextKey, data: result.history }); } catch (cause) { if (currentContext.current === snapshot.contextKey) postStatus("GENERAL_ERROR", cause instanceof Error ? cause.message : "Could not load application history."); } };
  const currentEditing = editing?.contextKey === contextKey ? editing : null; const currentHistory = history?.contextKey === contextKey ? history.data : null;
  return <section className="notices-page"><PageHeader title={`GST ${label(kind)}`} badge="BASIC" count={visiblePage?.rows.length ?? 0} subtext="Basic checks are month-by-month. Detailed checks are coming later." actions={[
    <button className="ghost-button" key="kind" type="button" onClick={() => setKind(kind === "appeal" ? "drc03" : "appeal")}>{kind === "appeal" ? "DRC-03" : "Appeals"}</button>,
    <button className="pill-button" key="sync" type="button" onClick={() => setPeriodPicker(true)}><RefreshCw size={15} />Basic Sync</button>,
    <button className="icon-button" key="export" type="button" title="Export appeals" aria-label="Export appeals" onClick={() => void exportRows()}><Download size={16} /></button>,
    <button className="icon-button" key="read" type="button" aria-label="Mark loaded applications as read" disabled={!visiblePage?.rows.length || Object.keys(pendingReads).some((key) => key.startsWith(`${contextKey}:`))} onClick={() => void setRead(visiblePage?.rows ?? [], true)}><Eye size={16} /></button>,
  ]} search={{ placeholder: `Search ${label(kind).toLowerCase()}...`, value: search, onChange: (event) => setSearch(event.target.value) }} filters={filters.map(([key, text]) => ({ label: text, count: visiblePage?.counts[key] ?? 0, active: filter === key, onClick: () => setFilter(key) }))} />
    {error ? <div className="notices-banner notices-banner--error">{error}</div> : null}
    {!visiblePage?.rows.length ? <div className="notices-empty"><h2>No {label(kind).toLowerCase()} found</h2><p>Select periods in the Appeals matrix, then Download to begin.</p></div> : null}
    {visiblePage?.rows.length ? <ApplicationsTable rows={visiblePage.rows} clientId={selectedClient.clientId} kind={kind} pending={pendingReads} onReadToggle={(row, read) => void setRead([row], read)} onEdit={(row) => setEditing({ contextKey, clientId: selectedClient.clientId, kind, row })} /> : null}
    {currentEditing ? <Editor snapshot={currentEditing} onClose={() => setEditing(null)} onSaved={(snapshot) => { if (currentContext.current === snapshot.contextKey) { setEditing(null); void load(target); } }} onHistory={() => void openHistory(currentEditing)} /> : null}
    {currentHistory ? <HistoryModal history={currentHistory} onClose={() => setHistory(null)} /> : null}
    {periodPicker ? <PeriodPicker chosen={chosenMonths} months={Object.keys(visiblePage?.months ?? {})} onClose={() => setPeriodPicker(false)} onToggle={(month) => setChosenMonths((current) => { const next = new Set(current); next.has(month) ? next.delete(month) : next.add(month); return next; })} onStart={() => { const months = [...chosenMonths]; setPeriodPicker(false); void startSync(months); }} /> : null}
  </section>;
}

function HistoryModal({ history, onClose }: { history: Array<Record<string, string>>; onClose: () => void }) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose });
  return <div className="client-modal-backdrop notice-history-modal-backdrop" role="presentation"><section ref={modalRef} className="notice-history-modal glass-panel" role="dialog" aria-modal="true" aria-labelledby="appeals-history-title" tabIndex={-1}><header><h2 id="appeals-history-title">Edit history</h2><button className="icon-button" type="button" aria-label="Close edit history" onClick={onClose}><span aria-hidden="true">×</span></button></header><div className="notice-history-modal__body">{history.map((entry, index) => <p key={`${entry.at}-${index}`}><strong>{entry.field_name}</strong>: {String(entry.old_value || "—")} → {String(entry.new_value || "—")}</p>)}</div></section></div>;
}

function PeriodPicker({ chosen, months, onClose, onToggle, onStart }: { chosen: Set<string>; months: string[]; onClose: () => void; onToggle: (month: string) => void; onStart: () => void }) { const modalRef = useModalAccessibility<HTMLElement>({ onClose }); const options = useMemo(() => months.length ? months : Array.from({ length: 24 }, (_, index) => { const date = new Date(); date.setMonth(date.getMonth() - index); return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`; }), [months]); return <div className="client-modal-backdrop notice-history-modal-backdrop" role="presentation"><section ref={modalRef} className="notice-history-modal glass-panel" role="dialog" aria-modal="true" aria-labelledby="appeals-period-picker-title" tabIndex={-1}><header><div><p>Basic sync</p><h2 id="appeals-period-picker-title">Select periods</h2></div><button className="icon-button" type="button" aria-label="Close period picker" onClick={onClose}><span aria-hidden="true">×</span></button></header><div className="notice-history-modal__body"><p>Select months, then Download to begin. Completed historical months can still be selected for overwrite checks.</p>{options.map((month) => <label key={month}><input type="checkbox" checked={chosen.has(month)} onChange={() => onToggle(month)} /> {month}</label>)}</div><footer><button className="ghost-button" type="button" onClick={onClose}>Cancel</button><button className="pill-button" type="button" disabled={!chosen.size} onClick={onStart}><Download size={15} />Download</button></footer></section></div>; }
function Editor({ snapshot, onClose, onSaved, onHistory }: { snapshot: EditorSnapshot; onClose: () => void; onSaved: (snapshot: EditorSnapshot) => void; onHistory: () => void }) { const { kind, row, clientId } = snapshot; const modalRef = useModalAccessibility<HTMLElement>({ onClose }); const [values, setValues] = useState({ ...row.local }); const [editor, setEditor] = useState(""); const [error, setError] = useState(""); const update = (field: keyof ApplicationLocal, value: string) => setValues((current) => ({ ...current, [field]: value })); const save = async () => { try { await requestJson(`/api/appeals/${kind}/${encodeURIComponent(row.arn_rfn)}`, { method: "PATCH", body: JSON.stringify({ client_id: clientId, expected_edit_revision: row.edit_revision, edited_by: editor, updates: values }) }); onSaved(snapshot); } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not save application changes."); } }; return <div className="client-modal-backdrop notice-edit-modal-backdrop" role="presentation"><section ref={modalRef} className="notice-edit-modal glass-panel" role="dialog" aria-modal="true" aria-labelledby="appeals-editor-title" tabIndex={-1}><header className="notice-edit-modal__header"><div><p>Edit {label(kind).slice(0, -1)}</p><h2 id="appeals-editor-title">ARN / RFN: {row.arn_rfn}</h2></div><div><button className="ghost-button" type="button" onClick={onHistory}><History size={15} />History</button><button className="icon-button" type="button" aria-label="Close application editor" onClick={onClose}><span aria-hidden="true">×</span></button></div></header><div className="notice-edit-modal__body"><div className="notice-edit-modal__top-grid"><label><span>Form No.</span><input value={row.portal.form_no || ""} disabled /></label><label><span>Date of Filing</span><input value={row.portal.filing_date || ""} disabled /></label><label><span>Period</span><input value={values.period || ""} onChange={(event) => update("period", event.target.value)} /></label><label><span>Due Date</span><input type="date" value={values.due_date || ""} onChange={(event) => update("due_date", event.target.value)} /></label></div><label className="notice-edit-modal__full"><span>Form Description</span><input value={row.portal.description || ""} disabled /></label><div className="notice-edit-modal__fields"><label><span>Workflow Status</span><input value={values.workflow_status || ""} onChange={(event) => update("workflow_status", event.target.value)} /></label><label><span>Follow-up</span><input value={values.follow_up || ""} onChange={(event) => update("follow_up", event.target.value)} /></label><label><span>Assigned To</span><input value={values.assigned_to || ""} onChange={(event) => update("assigned_to", event.target.value)} /></label><label className="notice-edit-modal__notes"><span>Notes / Comments</span><textarea value={values.notes || ""} onChange={(event) => update("notes", event.target.value)} /></label></div>{error ? <p className="client-modal__error">{error}</p> : null}</div><footer><label className="notice-edit-modal__editor"><span>Edited by *</span><input value={editor} onChange={(event) => setEditor(event.target.value)} /></label><div className="notice-edit-modal__actions"><button className="ghost-button" type="button" onClick={onClose}>Cancel</button><button className="pill-button" type="button" disabled={!editor.trim()} onClick={() => void save()}>Save</button></div></footer></section></div>; }
