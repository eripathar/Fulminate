import { useEffect, useMemo, useState, type ReactNode } from "react";
import { isApplicationAdmin } from "../../api/appSession";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Building2, Check, CircleDot, Filter, Folder, RotateCcw, Save, Search, Shield } from "lucide-react";
import { fetchClients, fetchSegmentCatalog } from "../../features/clients/api";
import type { ClientRecord, SelectedClient, SegmentCatalogItem } from "../../features/clients/records";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { fetchMcpToolPolicies, saveMcpToolPolicies, type McpToolPermission, type McpToolPolicy } from "./api";

const CORE_IDS = new Set(["get_fulminate_status", "task_status", "list_tasks", "manage_task", "search_clients", "list_clients", "list_segments", "list_segment_members"]);
const TASK_TOOL_ROWS = [["get_fulminate_status", "list_tasks"], ["task_status", "manage_task"]] as const;
const TASK_TOOL_IDS = TASK_TOOL_ROWS.flat();
const TASK_TOOL_ID_SET = new Set<string>(TASK_TOOL_IDS);
const CLIENT_TOOL_ROWS = [["search_clients", "list_clients"], ["list_segments", "list_segment_members"]] as const;
const CLIENT_TOOL_IDS = CLIENT_TOOL_ROWS.flat();
const CLIENT_TOOL_ID_SET = new Set<string>(CLIENT_TOOL_IDS);
const NOTICE_FETCH_TOOL_ROWS = [["fetch_notices", "fetch_appeals", "fetch_drc03s"]] as const;
const NOTICE_FETCH_TOOL_IDS = NOTICE_FETCH_TOOL_ROWS.flat();
const NOTICE_FETCH_TOOL_ID_SET = new Set<string>(NOTICE_FETCH_TOOL_IDS);
const NOTICE_LIST_TOOL_ROWS = [["list_notices", "list_appeals", "list_drc03s"]] as const;
const NOTICE_LIST_TOOL_IDS = NOTICE_LIST_TOOL_ROWS.flat();
const NOTICE_LIST_TOOL_ID_SET = new Set<string>(NOTICE_LIST_TOOL_IDS);
type PolicySource = "global" | "segment" | "custom";
type ScopeContext = "global" | "segment" | "client";
type ToolGroup = { id: "core" | "data"; label: string; subtitle: string; tools: McpToolPolicy[] };

const clientLabel = (client: ClientRecord | SelectedClient) => client.displayName || client.name || "Unnamed client";

function groupTools(tools: McpToolPolicy[]): ToolGroup[] {
  const groups: ToolGroup[] = [
    { id: "core", label: "CORE", subtitle: "Runtime and task management, client and identity scoping", tools: tools.filter((tool) => CORE_IDS.has(tool.id)) },
    { id: "data", label: "DATA", subtitle: "Local GST data and GST portal retrieval", tools: tools.filter((tool) => !CORE_IDS.has(tool.id)) },
  ];
  return groups.filter((group) => group.tools.length);
}

export function McpAccessSettingsPanel({ currentClient, onBack }: { currentClient: SelectedClient | null; onBack: () => void }) {
  const canEdit = isApplicationAdmin();
  const clientsQuery = useQuery({ queryKey: ["mcp-access-clients"], queryFn: fetchClients });
  const segmentsQuery = useQuery({ queryKey: ["mcp-access-segments"], queryFn: fetchSegmentCatalog });
  const policyQuery = useQuery({ queryKey: ["mcp-tool-policies"], queryFn: fetchMcpToolPolicies });
  const [selectedClientId, setSelectedClientId] = useState(currentClient?.clientId ?? "");
  const [selectedSegmentId, setSelectedSegmentId] = useState("");
  const [policySource, setPolicySource] = useState<PolicySource>(currentClient ? "custom" : "global");
  const [scopeContext, setScopeContext] = useState<ScopeContext>(currentClient ? "client" : "global");
  const [clientSearch, setClientSearch] = useState("");
  const [segmentSearch, setSegmentSearch] = useState("");
  const [toolSearch, setToolSearch] = useState("");
  const [tools, setTools] = useState<McpToolPolicy[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [infoOpen, setInfoOpen] = useState(true);
  const liveClients = clientsQuery.data?.clients ?? [];
  const liveSegments = segmentsQuery.data ?? [];
  const selectedClient = liveClients.find((client) => client.clientId === selectedClientId) ?? currentClient ?? liveClients[0] ?? null;
  const selectedSegment = liveSegments.find((segment) => segment.segmentId === selectedSegmentId) ?? liveSegments.find((segment) => selectedClient?.segments.includes(segment.displayName)) ?? null;
  const visibleClients = useMemo(() => liveClients.filter((client) => clientLabel(client).toLowerCase().includes(clientSearch.trim().toLowerCase())), [clientSearch, liveClients]);
  const visibleSegments = useMemo(() => liveSegments.filter((segment) => segment.displayName.toLowerCase().includes(segmentSearch.trim().toLowerCase())), [segmentSearch, liveSegments]);

  useEffect(() => { if (!selectedClientId && selectedClient) setSelectedClientId(selectedClient.clientId); }, [selectedClient, selectedClientId]);
  useEffect(() => { if (!selectedSegmentId && selectedSegment) setSelectedSegmentId(selectedSegment.segmentId); }, [selectedSegment, selectedSegmentId]);
  useEffect(() => { if (policyQuery.data) setTools(policyQuery.data); }, [policyQuery.data]);

  const groups = useMemo(() => {
    const needle = toolSearch.trim().toLowerCase();
    const visibleTools = needle ? tools.filter((tool) => `${tool.id} ${tool.description}`.toLowerCase().includes(needle)) : tools;
    return groupTools(visibleTools);
  }, [toolSearch, tools]);
  const permittedTools = tools.filter((tool) => tool.availability === "available" && tool.permission !== "off");
  const scopeHeading = policySource === "global"
    ? "Global"
    : policySource === "segment"
      ? selectedSegment?.displayName || "Segment"
      : selectedClient ? clientLabel(selectedClient) : "Client";
  const setPermission = (toolId: string, permission: McpToolPermission) => {
    if (!canEdit) return;
    setMessage("");
    setTools((current) => current.map((tool) => tool.id === toolId ? { ...tool, permission } : tool));
  };
  const setVisiblePermission = (permission: Exclude<McpToolPermission, "off">) => {
    const needle = toolSearch.trim().toLowerCase();
    if (!canEdit) return;
    setMessage("");
    setTools((current) => current.map((tool) => tool.availability === "available" && (!needle || `${tool.id} ${tool.description}`.toLowerCase().includes(needle)) ? { ...tool, permission } : tool));
  };
  const discard = () => { setTools(policyQuery.data ?? []); setMessage(""); };
  const save = async () => {
    if (!canEdit) return;
    setSaving(true); setMessage("");
    try { setTools(await saveMcpToolPolicies(tools)); setMessage("MCP tool policy saved."); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not save MCP tool policy."); }
    finally { setSaving(false); }
  };
  const selectGlobal = () => { setPolicySource("global"); setScopeContext("global"); };
  const selectSegment = (segment: SegmentCatalogItem) => { setSelectedSegmentId(segment.segmentId); setPolicySource("segment"); setScopeContext("segment"); };
  const selectClient = (client: ClientRecord) => { setSelectedClientId(client.clientId); setPolicySource("custom"); setScopeContext("client"); };

  return <div className="mcp-access-settings" data-scope-context={scopeContext} aria-label="MCP Access settings">
    <aside className="mcp-access-settings__rail">
      <header className="mcp-access-settings__rail-header"><div><CircleDot size={16} /><span>MCP ACCESS</span></div><i aria-hidden="true" /></header>
      <div className="mcp-access-settings__rail-body">
        <section><h3>SCOPE PRESETS</h3><button className={`mcp-access-settings__global${policySource === "global" ? " is-selected" : ""}`} type="button" onClick={selectGlobal}><CircleDot size={8} /> Global <span>Default</span></button></section>
        <ScopeList title="SEGMENTS" count={`${liveSegments.length} TOTAL`} search={segmentSearch} placeholder="Search segments..." onSearch={setSegmentSearch}>
          {visibleSegments.map((segment) => <button key={segment.segmentId} type="button" className={selectedSegment?.segmentId === segment.segmentId && policySource === "segment" ? "is-selected" : ""} onClick={() => selectSegment(segment)}><span><Folder size={12} />{segment.displayName} ({segment.memberCount})</span><em>{selectedSegment?.segmentId === segment.segmentId ? "Selected" : "Global"}</em></button>)}
        </ScopeList>
        <ScopeList title="CLIENTS" count={`${visibleClients.length} SHOWN`} search={clientSearch} placeholder="Search clients..." onSearch={setClientSearch}>
          {visibleClients.map((client) => <button key={client.clientId} type="button" className={selectedClient?.clientId === client.clientId && policySource === "custom" ? "is-selected" : ""} onClick={() => selectClient(client)}><span>{clientLabel(client)}</span><em>{selectedClient?.clientId === client.clientId ? "Selected" : "Global"}</em></button>)}
          {!clientsQuery.isLoading && !visibleClients.length ? <p className="mcp-access-settings__empty">No clients found.</p> : null}
        </ScopeList>
      </div>
    </aside>
    <main className="mcp-access-settings__main">
      <header className="mcp-access-settings__toolbar">
        <button className="mcp-access-settings__back" type="button" onClick={onBack}><ArrowLeft size={15} /> Back to Settings</button>
        <div className="mcp-access-settings__identity">
          <div className="mcp-access-settings__identity-icon">{policySource === "global" ? <Shield size={21} /> : policySource === "segment" ? <Folder size={21} /> : <Building2 size={21} />}</div>
          <div><div className="mcp-access-settings__identity-title"><h2>{scopeHeading}</h2></div><div className="mcp-access-settings__meta"><strong>{permittedTools.length} / {tools.length} Tools Permitted</strong><b>&bull;</b><span>{policySource === "global" ? "Global" : policySource === "segment" ? "Segment" : "Client"}</span></div><p className="mcp-access-settings__connector-note">Visual scope only &mdash; saved permissions apply to this MCP connector across all scopes.</p></div>
          <PolicySourceCapsule value={policySource} onChange={(source) => { setPolicySource(source); setScopeContext(source === "custom" ? "client" : source); }} />
        </div>
        <div className="mcp-access-settings__actions"><label><Filter size={14} /><input aria-label="Filter tools in view" value={toolSearch} onChange={(event) => setToolSearch(event.target.value)} placeholder="Filter tools in view..." /></label><button type="button" disabled={!canEdit || !tools.length} onClick={() => setVisiblePermission("allow")}><Check size={13} /> Enable All</button><button type="button" disabled={!canEdit || !tools.length} onClick={() => setVisiblePermission("ask")}><Shield size={13} /> Ask All (Strict)</button><button type="button" onClick={discard}><RotateCcw size={13} /> Reset</button></div>
      </header>
      {!canEdit ? <p role="status" className="mcp-access-settings__empty-main">Administrator access is required to change MCP permissions.</p> : null}
      {policyQuery.isLoading ? <p className="mcp-access-settings__empty-main">Loading MCP policy...</p> : null}
      {policyQuery.error ? <p className="mcp-access-settings__empty-main">Could not load MCP tool policy.</p> : null}
      {!policyQuery.isLoading && !policyQuery.error ? <div className="mcp-access-settings__matrix">{groups.length ? groups.map((group) => <ToolGroupTable key={group.id} group={group} readOnly={!canEdit} onChange={setPermission} />) : <div className="mcp-access-settings__empty-state"><Search size={28} /><strong>No matching tools</strong><p>Try a different filter.</p></div>}</div> : <div />}
      <footer className="mcp-access-settings__footer"><div><strong>KEY:</strong><span>Enabled</span><span>Disabled</span><span className="allow">Allow</span> Auto-executes <span className="ask">Ask</span> Desktop approval</div><div>{message ? <span role="status">{message}</span> : null}<button type="button" onClick={discard}>Discard Changes</button><button className="save" type="button" disabled={!canEdit || saving || !tools.length} onClick={() => void save()}><Save size={14} /> {saving ? "Saving..." : "Save Policy"}</button></div></footer>
    </main>
    <McpPolicyInfoDialog open={infoOpen} onClose={() => setInfoOpen(false)} />
  </div>;
}

function ScopeList({ title, count, search, placeholder, onSearch, children }: { title: string; count: string; search: string; placeholder: string; onSearch: (value: string) => void; children: ReactNode }) {
  return <section className={`mcp-access-settings__scope-list mcp-access-settings__scope-list--${title.toLowerCase()}`}><div className="mcp-access-settings__section-title"><h3>{title}</h3><span>{count}</span></div><label className="mcp-access-settings__search"><Search size={12} /><input aria-label={placeholder} value={search} onChange={(event) => onSearch(event.target.value)} placeholder={placeholder} /></label><div className="mcp-access-settings__scope-items">{children}</div></section>;
}

function PolicySourceCapsule({ value, onChange }: { value: PolicySource; onChange: (value: PolicySource) => void }) {
  return <div className="mcp-access-settings__source-capsule" role="group" aria-label="Visual scope context">{(["global", "segment", "custom"] as const).map((source) => <button key={source} type="button" aria-pressed={value === source} className={value === source ? "is-selected" : ""} onClick={() => onChange(source)}>{value === source ? <i aria-hidden="true" /> : null}{source === "custom" ? "Custom" : source[0].toUpperCase() + source.slice(1)}</button>)}</div>;
}

function McpPolicyInfoDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const dialogRef = useModalAccessibility<HTMLDivElement>({ onClose, enabled: open });
  if (!open) return null;
  return <div className="mcp-access-settings__coming-soon-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div ref={dialogRef} className="mcp-access-settings__coming-soon glass-panel" role="dialog" aria-modal="true" aria-labelledby="mcp-policy-info-title" tabIndex={-1}>
      <Shield size={24} />
      <div><h2 id="mcp-policy-info-title">MCP security notice</h2><ol>
        <li><strong>Connected MCP clients can receive your data.</strong> Enabling MCP allows the MCP client you connect to access information through permitted tools. Results may include client details, GST data, notices, and files. If that client uses an LLM or cloud service, information returned by Fulminate may be sent to and processed by that provider under its privacy and retention policies.</li>
        <li><strong>Permissions currently apply globally.</strong> Saved permissions apply to this MCP connector across all clients and segments. Segment- and client-specific permissions are work in progress; selecting a client or segment here does not restrict access to it.</li>
        <li><strong>Enable only the tools you need.</strong> By default, only status and task controls are enabled; all other tools are off. Enable additional tools when needed. For data-access tools, choose <strong>Ask</strong> to require desktop approval before execution, and turn tools off when finished.</li>
      </ol></div>
      <button className="pill-button" type="button" onClick={onClose}>Got it</button>
    </div>
  </div>;
}

function ToolGroupTable({ group, readOnly, onChange }: { group: ToolGroup; readOnly: boolean; onChange: (toolId: string, permission: McpToolPermission) => void }) {
  const taskTools = group.tools.filter((tool) => TASK_TOOL_ID_SET.has(tool.id));
  const clientTools = group.tools.filter((tool) => CLIENT_TOOL_ID_SET.has(tool.id));
  const noticeFetchTools = group.tools.filter((tool) => NOTICE_FETCH_TOOL_ID_SET.has(tool.id));
  const noticeListTools = group.tools.filter((tool) => NOTICE_LIST_TOOL_ID_SET.has(tool.id));
  const individualTools = group.tools.filter((tool) => !TASK_TOOL_ID_SET.has(tool.id) && !CLIENT_TOOL_ID_SET.has(tool.id) && !NOTICE_FETCH_TOOL_ID_SET.has(tool.id) && !NOTICE_LIST_TOOL_ID_SET.has(tool.id));
  return <section className="mcp-access-settings__tool-group"><header><div><i /><h3>{group.label}</h3><span>({group.tools.length} tools)</span></div><p>{group.subtitle}</p></header><div className="mcp-access-settings__table"><div className="mcp-access-settings__table-head"><span>TOOL</span><span>DESCRIPTION</span><span>PERMISSION</span></div>{taskTools.length ? <GroupedToolPolicyRow label="Task tools" tools={taskTools} rows={TASK_TOOL_ROWS} description="Check Fulminate status, monitor tasks, and cancel active tasks." readOnly={readOnly} onChange={onChange} /> : null}{clientTools.length ? <GroupedToolPolicyRow label="Client tools" tools={clientTools} rows={CLIENT_TOOL_ROWS} description="Search clients and view client, segment, and segment member details." readOnly={readOnly} onChange={onChange} /> : null}{noticeFetchTools.length ? <GroupedToolPolicyRow label="Proceeding retrieval tools" tools={noticeFetchTools} rows={NOTICE_FETCH_TOOL_ROWS} description="Fetch notices, appeals, and DRC-03s from the GST portal." readOnly={readOnly} onChange={onChange} /> : null}{noticeListTools.length ? <GroupedToolPolicyRow label="Proceeding list tools" tools={noticeListTools} rows={NOTICE_LIST_TOOL_ROWS} description="List stored notices, appeals, and DRC-03 records." readOnly={readOnly} onChange={onChange} /> : null}{individualTools.map((tool) => { const unavailable = tool.availability === "unavailable"; const enabled = !unavailable && tool.permission !== "off"; return <div className={`mcp-access-settings__tool-row${tool.permission === "ask" ? " is-ask" : ""}${!enabled ? " is-off" : ""}`} key={tool.id}><label><input type="checkbox" checked={enabled} disabled={readOnly || unavailable} onChange={(event) => onChange(tool.id, event.target.checked ? "allow" : "off")} /><span>{tool.id}</span></label><p>{tool.description}</p><PermissionControl label={tool.id} permission={tool.permission} disabled={readOnly || unavailable} onChange={(permission) => onChange(tool.id, permission)} /></div>; })}</div></section>;
}

function GroupedToolPolicyRow({ label, tools, rows, description, readOnly, onChange }: { label: string; readOnly: boolean; tools: McpToolPolicy[]; rows: readonly (readonly string[])[]; description: string; onChange: (toolId: string, permission: McpToolPermission) => void }) {
  const permission = tools.every((tool) => tool.permission === tools[0]?.permission) ? tools[0]?.permission : "ask";
  const unavailable = tools.some((tool) => tool.availability === "unavailable");
  const setPermission = (nextPermission: McpToolPermission) => tools.forEach((tool) => onChange(tool.id, nextPermission));
  return <div className={`mcp-access-settings__tool-row mcp-access-settings__tool-row--group${rows.length === 1 ? " is-compact" : ""}${permission === "ask" ? " is-ask" : ""}${permission === "off" ? " is-off" : ""}`}><label className="mcp-access-settings__group-tool-label"><input type="checkbox" checked={permission !== "off"} disabled={readOnly || unavailable} onChange={(event) => setPermission(event.target.checked ? "allow" : "off")} /><div className="mcp-access-settings__group-tool-names">{rows.map((row, index) => <div key={index}>{row.filter((id) => tools.some((tool) => tool.id === id)).map((id) => <span key={id}>{id}</span>)}</div>)}</div></label><p>{description}</p><PermissionControl label={label} permission={permission} disabled={readOnly || unavailable} onChange={setPermission} /></div>;
}

function PermissionControl({ label, permission, disabled, onChange }: { label: string; permission: McpToolPermission; disabled: boolean; onChange: (permission: McpToolPermission) => void }) {
  return <div className="mcp-access-settings__permission" role="group" aria-label={`${label} permission`}><button aria-pressed={permission === "allow"} className={permission === "allow" ? "is-allow" : ""} disabled={disabled} type="button" onClick={() => onChange("allow")}>Allow</button><button aria-pressed={permission === "ask"} className={permission === "ask" ? "is-ask" : ""} disabled={disabled} type="button" onClick={() => onChange("ask")}>{permission === "ask" ? <Shield size={12} /> : null}Ask</button><button aria-pressed={permission === "off"} className={permission === "off" ? "is-off" : ""} disabled={disabled} type="button" onClick={() => onChange("off")}>Off</button></div>;
}
