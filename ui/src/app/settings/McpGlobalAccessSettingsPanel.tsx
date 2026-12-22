import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { isApplicationAdmin } from "../../api/appSession";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Filter, RotateCcw, Save, Search, Shield, X } from "lucide-react";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import {
  fetchMcpClientConfig, fetchMcpSecurityNoticeSuppressed, fetchMcpToolPolicies,
  openMcpClientFolder, openMcpSetupHelp, saveMcpToolPolicies, suppressMcpSecurityNotice,
  type McpClient, type McpToolPermission, type McpToolPolicy,
} from "./api";

const STATUS_TOOL = "get_fulminate_status";
const CORE_IDS = new Set([STATUS_TOOL, "task_status", "list_tasks", "manage_task", "search_clients", "list_clients", "list_segments", "list_segment_members"]);
const TASK_TOOL_ROWS = [["list_tasks", "task_status"], ["manage_task"]] as const;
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
const CLIENT_CONFIGS = [
  { id: "claude_desktop", label: "Claude Desktop", file: "claude_desktop_config.json", section: "mcpServers" },
  { id: "antigravity", label: "Antigravity", file: "mcp_config.json", section: "mcpServers" },
  { id: "codex", label: "ChatGPT / Codex", file: "config.toml", section: "End of file" },
] as const;
const OPEN_CONFIG_FAILURE = "Could not open it. Try again or open it manually.";
type ToolGroup = { id: "core" | "data"; label: string; subtitle: string; tools: McpToolPolicy[] };

function groupTools(tools: McpToolPolicy[]): ToolGroup[] {
  const groups: ToolGroup[] = [
    { id: "core", label: "CORE", subtitle: "Runtime and task management, client and identity scoping", tools: tools.filter((tool) => CORE_IDS.has(tool.id)) },
    { id: "data", label: "DATA", subtitle: "Local GST data and GST portal retrieval", tools: tools.filter((tool) => !CORE_IDS.has(tool.id)) },
  ];
  return groups.filter((group) => group.tools.length);
}

export function McpGlobalAccessSettingsPanel() {
  const canEdit = isApplicationAdmin();
  const noticeQuery = useQuery({ queryKey: ["mcp-security-notice"], queryFn: fetchMcpSecurityNoticeSuppressed, retry: false });
  const [noticeDismissed, setNoticeDismissed] = useState(false);
  const policyQuery = useQuery({ queryKey: ["mcp-tool-policies"], queryFn: fetchMcpToolPolicies });
  const configQuery = useQuery({ queryKey: ["mcp-client-config"], queryFn: fetchMcpClientConfig, enabled: canEdit, retry: false });
  const [permissionsOpen, setPermissionsOpen] = useState(false);
  const permissionsButtonRef = useRef<HTMLButtonElement>(null);
  const closePermissions = () => setPermissionsOpen(false);
  const permissionsDialogRef = useModalAccessibility<HTMLElement>({
    enabled: permissionsOpen,
    onClose: closePermissions,
    fallbackFocusRef: permissionsButtonRef,
  });
  const [copied, setCopied] = useState<McpClient | null>(null);
  const [copying, setCopying] = useState(false);
  const [rowMessages, setRowMessages] = useState<Partial<Record<McpClient, string>>>({});
  const [helpMessage, setHelpMessage] = useState("");
  const [toolSearch, setToolSearch] = useState("");
  const [tools, setTools] = useState<McpToolPolicy[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => { if (policyQuery.data) setTools(policyQuery.data); }, [policyQuery.data]);

  const groups = useMemo(() => {
    const needle = toolSearch.trim().toLowerCase();
    const visibleTools = needle ? tools.filter((tool) => `${tool.id} ${tool.description}`.toLowerCase().includes(needle)) : tools;
    return groupTools(visibleTools);
  }, [toolSearch, tools]);
  const permittedTools = tools.filter((tool) => tool.availability === "available" && tool.permission !== "off");
  const config = configQuery.data;
  const configDisabled = !canEdit || !config?.available || configQuery.isError;
  const configMessage = !canEdit ? "Administrator access required."
    : configQuery.error?.message ?? (config?.available === false ? config.message : "");
  const setRowMessage = (client: McpClient, value: string) => setRowMessages((current) => ({ ...current, [client]: value }));
  const copyConfig = async (client: McpClient) => {
    setCopied(null);
    setCopying(true);
    setRowMessage(client, "");
    try {
      const latest = await fetchMcpClientConfig();
      if (!latest.available) { setRowMessage(client, latest.message); return; }
      await navigator.clipboard.writeText(latest.clients[client].copy_text);
      setCopied(client);
    } catch {
      setRowMessage(client, "Copy failed. Try again.");
    } finally {
      setCopying(false);
    }
  };
  const openConfigFolder = async (client: McpClient) => {
    setRowMessage(client, "");
    try {
      const result = await openMcpClientFolder(client);
      if (result.message) setRowMessage(client, result.message);
    } catch {
      setRowMessage(client, OPEN_CONFIG_FAILURE);
    }
  };
  const openConfigHelp = async () => {
    setHelpMessage("");
    try {
      const result = await openMcpSetupHelp();
      if (!result.opened) setHelpMessage(result.message);
    } catch {
      setHelpMessage(OPEN_CONFIG_FAILURE);
    }
  };
  const setPermission = (toolId: string, permission: McpToolPermission) => {
    if (!canEdit || toolId === STATUS_TOOL) return;
    setMessage("");
    setTools((current) => current.map((tool) => tool.id === toolId ? { ...tool, permission } : tool));
  };
  const setVisiblePermission = (permission: Exclude<McpToolPermission, "off">) => {
    const needle = toolSearch.trim().toLowerCase();
    if (!canEdit) return;
    setMessage("");
    setTools((current) => current.map((tool) => tool.id !== STATUS_TOOL && tool.availability === "available" && (!needle || `${tool.id} ${tool.description}`.toLowerCase().includes(needle)) ? { ...tool, permission } : tool));
  };
  const discard = () => { setTools(policyQuery.data ?? []); setMessage(""); };
  const save = async () => {
    if (!canEdit) return;
    setSaving(true); setMessage("");
    try { setTools(await saveMcpToolPolicies(tools)); setMessage("MCP tool policy saved."); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not save MCP tool policy."); }
    finally { setSaving(false); }
  };
  return <div className="mcp-access-settings mcp-access-settings--global" data-scope-context="global" aria-label="MCP Access settings">
    <div className="mcp-access-settings__permissions-entry">
      <div><strong>Tools permission</strong><small>Manage tool access and approvals.</small></div>
      <button ref={permissionsButtonRef} className="unified-settings-action" type="button"
        aria-haspopup="dialog" aria-label="Change MCP tool permissions" disabled={noticeQuery.isLoading}
        onClick={() => setPermissionsOpen(true)}>Change</button>
    </div>
    <section className="mcp-access-settings__configuration" aria-labelledby="mcp-client-config-heading">
      <h3 id="mcp-client-config-heading">MCP Configuration</h3>
      <p>Copy the configuration, use Show in folder, then open the file and paste into the section shown below.</p>
      {configMessage ? <p role="status">{configMessage}</p> : null}
      {canEdit && config?.available && config.note ? <p>{config.note}</p> : null}
      {CLIENT_CONFIGS.map(({ id, label, file, section }) => <div className="mcp-access-settings__client-config" key={id}>
        <h4>{label}</h4>
        <div className="mcp-access-settings__client-config-row">
          <div><div>File: {file}</div><div>Section: {section}</div></div>
          <div className="mcp-access-settings__client-config-actions">
            <button type="button" className="mcp-access-settings__copy" disabled={configDisabled || copying} onClick={() => void copyConfig(id)}>{copied === id ? "Copied" : "Copy Config"}</button>
            <button type="button" disabled={configDisabled} onClick={() => void openConfigFolder(id)}>Show in folder</button>
          </div>
        </div>
        {rowMessages[id] ? <p role="status">{rowMessages[id]}</p> : null}
      </div>)}
      <footer>
        <p>Preserve existing settings. Replace any previous Fulminate entry. Save the file and restart your AI application.</p>
        <button className="mcp-access-settings__setup-help" type="button" disabled={configDisabled} onClick={() => void openConfigHelp()}>Setup Help</button>
        {helpMessage ? <p role="status">{helpMessage}</p> : null}
      </footer>
    </section>
    <McpSecurityNotice open={!noticeDismissed && !noticeQuery.isLoading && (noticeQuery.isError || !noticeQuery.data)} onClose={() => setNoticeDismissed(true)} />
    {permissionsOpen ? createPortal(
      <div className="mcp-access-settings__permissions-backdrop" role="presentation"
        onClick={(event) => { if (event.target === event.currentTarget) closePermissions(); }}>
        <section ref={permissionsDialogRef} className="mcp-access-settings__main mcp-access-settings__permissions-dialog"
          role="dialog" aria-modal="true" aria-labelledby="mcp-tool-permissions-title" tabIndex={-1}>
          <header className="mcp-access-settings__toolbar">
            <div className="mcp-access-settings__identity">
              <div className="mcp-access-settings__identity-icon"><Shield size={21} aria-hidden="true" /></div>
              <div>
                <div className="mcp-access-settings__identity-title"><h2 id="mcp-tool-permissions-title">MCP Tool Permissions</h2></div>
                <div className="mcp-access-settings__meta"><strong>{permittedTools.length} / {tools.length} Tools Permitted</strong><b>&bull;</b><span>Global</span></div>
                <p className="mcp-access-settings__connector-note">These tool permissions apply across all clients and segments for this MCP connector.</p>
              </div>
              <button className="icon-button mcp-access-settings__permissions-close" type="button" aria-label="Close MCP tool permissions" onClick={closePermissions}>
                <X size={18} aria-hidden="true" />
              </button>
            </div>
            <div className="mcp-access-settings__actions"><label><Filter size={14} /><input aria-label="Filter tools in view" value={toolSearch} onChange={(event) => setToolSearch(event.target.value)} placeholder="Filter tools in view..." /></label><button type="button" disabled={!canEdit || !tools.length} onClick={() => setVisiblePermission("allow")}><Check size={13} /> Enable All</button><button type="button" disabled={!canEdit || !tools.length} onClick={() => setVisiblePermission("ask")}><Shield size={13} /> Ask All (Strict)</button><button type="button" onClick={discard}><RotateCcw size={13} /> Reset</button></div>
          </header>
          <div className="mcp-access-settings__matrix">
            {!canEdit ? <p role="status" className="mcp-access-settings__empty-main">Administrator access is required to change MCP permissions.</p> : null}
            {policyQuery.isLoading ? <p className="mcp-access-settings__empty-main">Loading MCP policy...</p> : null}
            {policyQuery.error ? <p className="mcp-access-settings__empty-main">Could not load MCP tool policy.</p> : null}
            {!policyQuery.isLoading && !policyQuery.error ? groups.length ? groups.map((group) => <ToolGroupTable key={group.id} group={group} readOnly={!canEdit} onChange={setPermission} />) : <div className="mcp-access-settings__empty-state"><Search size={28} /><strong>No matching tools</strong><p>Try a different filter.</p></div> : null}
          </div>
          <footer className="mcp-access-settings__footer"><div><strong>KEY:</strong><span>Enabled</span><span>Disabled</span><span className="allow">Allow</span> Auto-executes <span className="ask">Ask</span> Desktop approval</div><div>{message ? <span role="status">{message}</span> : null}<button type="button" onClick={discard}>Discard Changes</button><button className="save" type="button" disabled={!canEdit || saving || !tools.length} onClick={() => void save()}><Save size={14} /> {saving ? "Saving..." : "Save Policy"}</button></div></footer>
        </section>
      </div>, document.body,
    ) : null}
  </div>;
}

function McpSecurityNotice({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [suppress, setSuppress] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const close = async () => {
    if (!suppress) { onClose(); return; }
    setSaving(true);
    try { await suppressMcpSecurityNotice(); queryClient.setQueryData(["mcp-security-notice"], true); onClose(); }
    catch { setError("Could not save your preference. Please try again."); }
    finally { setSaving(false); }
  };
  const dialogRef = useModalAccessibility<HTMLDivElement>({ onClose: () => { if (!saving) onClose(); }, enabled: open });
  if (!open) return null;
  return <div className="mcp-access-settings__coming-soon-backdrop" role="presentation">
    <div ref={dialogRef} className="mcp-access-settings__coming-soon mcp-access-settings__security-notice glass-panel" role="dialog" aria-modal="true" aria-labelledby="mcp-global-notice-title" tabIndex={-1}>
      <div className="mcp-access-settings__notice-heading"><Shield size={24} aria-hidden="true" /><h2 id="mcp-global-notice-title">MCP security notice</h2></div>
      <ol>
        <li><strong>Connected MCP clients can receive your data.</strong> Permitted tools may return client details, GST data, notices, and files. A connected AI or cloud service may process this information under its own policies.</li>
        <li><strong>Permissions apply globally.</strong> Saved permissions apply to this MCP connector across all clients and segments.</li>
        <li><strong>Enable only the tools you need.</strong> Allow runs automatically; Ask requires desktop approval; Off blocks the tool.</li>
      </ol>
      {error ? <p className="mcp-access-settings__notice-error" role="alert">{error}</p> : null}
      <div className="mcp-access-settings__notice-actions">
        <label><input type="checkbox" checked={suppress} disabled={saving} onChange={(event) => setSuppress(event.target.checked)} /> Don't show again</label>
        <button className="pill-button" type="button" disabled={saving} onClick={() => void close()}>{saving ? "Saving..." : "Got it"}</button>
      </div>
    </div>
  </div>;
}

function ToolGroupTable({ group, readOnly, onChange }: { group: ToolGroup; readOnly: boolean; onChange: (toolId: string, permission: McpToolPermission) => void }) {
  const taskTools = group.tools.filter((tool) => TASK_TOOL_ID_SET.has(tool.id));
  const clientTools = group.tools.filter((tool) => CLIENT_TOOL_ID_SET.has(tool.id));
  const noticeFetchTools = group.tools.filter((tool) => NOTICE_FETCH_TOOL_ID_SET.has(tool.id));
  const noticeListTools = group.tools.filter((tool) => NOTICE_LIST_TOOL_ID_SET.has(tool.id));
  const individualTools = group.tools.filter((tool) => !TASK_TOOL_ID_SET.has(tool.id) && !CLIENT_TOOL_ID_SET.has(tool.id) && !NOTICE_FETCH_TOOL_ID_SET.has(tool.id) && !NOTICE_LIST_TOOL_ID_SET.has(tool.id));
  return <section className="mcp-access-settings__tool-group"><header><div><i /><h3>{group.label}</h3><span>({group.tools.length} tools)</span></div><p>{group.subtitle}</p></header><div className="mcp-access-settings__table"><div className="mcp-access-settings__table-head"><span>TOOL</span><span>DESCRIPTION</span><span>PERMISSION</span></div>{taskTools.length ? <GroupedToolPolicyRow label="Task tools" tools={taskTools} rows={TASK_TOOL_ROWS} description="Monitor tasks and cancel active tasks." readOnly={readOnly} onChange={onChange} /> : null}{clientTools.length ? <GroupedToolPolicyRow label="Client tools" tools={clientTools} rows={CLIENT_TOOL_ROWS} description="Search clients and view client, segment, and segment member details." readOnly={readOnly} onChange={onChange} /> : null}{noticeFetchTools.length ? <GroupedToolPolicyRow label="Proceeding retrieval tools" tools={noticeFetchTools} rows={NOTICE_FETCH_TOOL_ROWS} description="Fetch notices, appeals, and DRC-03s from the GST portal." readOnly={readOnly} onChange={onChange} /> : null}{noticeListTools.length ? <GroupedToolPolicyRow label="Proceeding list tools" tools={noticeListTools} rows={NOTICE_LIST_TOOL_ROWS} description="List stored notices, appeals, and DRC-03 records." readOnly={readOnly} onChange={onChange} /> : null}{individualTools.map((tool) => {
    if (tool.id === STATUS_TOOL) return <div className="mcp-access-settings__tool-row mcp-access-settings__tool-row--fixed" key={tool.id}><span>{tool.id}</span><p>{tool.description}</p><span>Always on</span></div>;
    const unavailable = tool.availability === "unavailable";
    const enabled = !unavailable && tool.permission !== "off";
    return <div className={`mcp-access-settings__tool-row${tool.permission === "ask" ? " is-ask" : ""}${!enabled ? " is-off" : ""}`} key={tool.id}><label><input type="checkbox" checked={enabled} disabled={readOnly || unavailable} onChange={(event) => onChange(tool.id, event.target.checked ? "allow" : "off")} /><span>{tool.id}</span></label><p>{tool.description}</p><PermissionControl label={tool.id} permission={tool.permission} disabled={readOnly || unavailable} onChange={(permission) => onChange(tool.id, permission)} /></div>;
  })}</div></section>;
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
