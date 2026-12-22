import { useEffect, useMemo, useState } from "react";
import { requestJson } from "../../api/client";
import { fetchClients, fetchSegmentCatalog } from "../../features/clients/api";
import { ClientTargetSelector, formatSelectedNames, type ClientTargetSelection } from "../../features/clients/components/ClientTargetSelector";
import type { ClientRecord, SegmentCatalogItem } from "../../features/clients/records";

type AppUser = { user_id: string; username: string; role: "admin" | "user"; enabled: boolean };
type Grants = { client_ids: string[]; segment_ids: string[] };

type EditableUser = AppUser & { grants: Grants };

export function UserAccessSettingsPanel() {
  const [users, setUsers] = useState<EditableUser[]>([]);
  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [segments, setSegments] = useState<SegmentCatalogItem[]>([]);
  const [selected, setSelected] = useState<EditableUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const [usersResponse, clientsResponse, segmentsResponse] = await Promise.all([
        requestJson<{ users: AppUser[] }>("/api/app-auth/users"), fetchClients(), fetchSegmentCatalog(),
      ]);
      const grants = await Promise.all(usersResponse.users.map((user) => requestJson<Grants>(`/api/app-auth/users/${encodeURIComponent(user.user_id)}/grants`)));
      setUsers(usersResponse.users.map((user, index) => ({ ...user, grants: grants[index] })));
      setClients(clientsResponse.clients);
      setSegments(segmentsResponse);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load user access.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(); }, []);

  return <section className="user-access-settings">
    <div className="user-access-settings__heading"><div><strong>User access</strong><small>Admins have all clients. Users receive direct client and segment grants.</small></div><button type="button" disabled={saving} onClick={() => setSelected({ user_id: "", username: "", role: "user", enabled: true, grants: { client_ids: [], segment_ids: [] } })}>Create user</button></div>
    {error ? <div className="client-modal__error">{error}<button type="button" onClick={() => void load()}>Retry</button></div> : null}
    {loading ? <p className="global-settings-modal__message">Loading users...</p> : null}
    {!loading ? <div className="user-access-settings__list" role="list">
      {users.map((user) => <UserLine key={user.user_id} user={user} clients={clients} segments={segments} disabled={saving} onEdit={() => setSelected(user)} />)}
      {!users.length ? <p className="global-settings-modal__message">No users found.</p> : null}
    </div> : null}
    {selected ? <UserEditor key={selected.user_id || "new"} user={selected} clients={clients} segments={segments} onBusyChange={setSaving} onClose={() => setSelected(null)} onSaved={async () => { setSelected(null); await load(); }} /> : null}
  </section>;
}

function UserLine({ user, clients, segments, disabled, onEdit }: { user: EditableUser; clients: ClientRecord[]; segments: SegmentCatalogItem[]; disabled: boolean; onEdit: () => void }) {
  return <div className="user-access-settings__line" role="listitem">
    <span><strong>{user.username}</strong><small>{user.enabled ? user.role === "admin" ? "Admin · all clients" : scopeLabel(user.grants, clients, segments) : "Disabled"}</small></span>
    <button type="button" disabled={disabled} onClick={onEdit}>Edit</button>
  </div>;
}

function UserEditor({ user, clients, segments, onClose, onSaved, onBusyChange }: { user: EditableUser; clients: ClientRecord[]; segments: SegmentCatalogItem[]; onClose: () => void; onSaved: () => Promise<void>; onBusyChange: (busy: boolean) => void }) {
  const [username, setUsername] = useState(user.username);
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"admin" | "user">(user.role);
  const [selection, setSelection] = useState<ClientTargetSelection>({ clientIds: user.grants.client_ids, segmentIds: user.grants.segment_ids });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const isNew = !user.user_id;
  const selectionSummary = useMemo(() => scopeLabel({ client_ids: selection.clientIds, segment_ids: selection.segmentIds }, clients, segments), [clients, segments, selection]);

  const save = async () => {
    setBusy(true);
    onBusyChange(true);
    setError("");
    try {
      let userId = user.user_id;
      if (isNew) {
        const created = await requestJson<{ user_id: string }>("/api/app-auth/users", { method: "POST", body: JSON.stringify({ username, password, role }) });
        userId = created.user_id;
      } else {
        await requestJson(`/api/app-auth/users/${encodeURIComponent(userId)}`, { method: "PATCH", body: JSON.stringify({ username, password, role }) });
      }
      await requestJson(`/api/app-auth/users/${encodeURIComponent(userId)}/grants`, { method: "PUT", body: JSON.stringify({ client_ids: selection.clientIds, segment_ids: selection.segmentIds }) });
      await onSaved();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save user access.");
    } finally {
      setBusy(false);
      onBusyChange(false);
    }
  };

  const disable = async () => {
    if (!user.user_id || !window.confirm(`Disable ${user.username}?`)) return;
    setBusy(true);
    onBusyChange(true);
    setError("");
    try {
      await requestJson(`/api/app-auth/users/${encodeURIComponent(user.user_id)}/disable`, { method: "POST", body: "{}" });
      await onSaved();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not disable user.");
    } finally {
      setBusy(false);
      onBusyChange(false);
    }
  };

  return <div className="user-access-settings__editor">
    <label>Username<input value={username} autoComplete="off" onChange={(event) => setUsername(event.target.value)} disabled={busy} /></label>
    <label>{isNew ? "Password (at least 8 characters)" : "New password (optional, at least 8 characters)"}<input type="password" minLength={8} value={password} autoComplete="new-password" onChange={(event) => setPassword(event.target.value)} disabled={busy} /></label>
    <label>Role<select value={role} onChange={(event) => setRole(event.target.value as "admin" | "user")} disabled={busy}><option value="admin">Admin</option><option value="user">User</option></select></label>
    {role === "user" ? <><ClientTargetSelector clients={clients} segments={segments} selection={selection} disabled={busy} onChange={setSelection} /><p className="user-access-settings__summary">{selectionSummary}</p></> : <p className="user-access-settings__summary">Admins can access all clients.</p>}
    {error ? <p className="client-modal__error">{error}</p> : null}
    <div className="user-access-settings__actions"><button type="button" onClick={onClose} disabled={busy}>Cancel</button>{!isNew && user.enabled ? <button type="button" onClick={() => void disable()} disabled={busy}>Disable</button> : null}<button type="button" onClick={() => void save()} disabled={busy || !username.trim() || (isNew && !password)}>{busy ? "Saving..." : "Save"}</button></div>
  </div>;
}

function scopeLabel(grants: Grants, clients: ClientRecord[], segments: SegmentCatalogItem[]): string {
  const clientNames = grants.client_ids.map((id) => clients.find((client) => client.clientId === id)?.name).filter((name): name is string => Boolean(name));
  const segmentNames = grants.segment_ids.map((id) => segments.find((segment) => segment.segmentId === id)?.displayName).filter((name): name is string => Boolean(name));
  const values = [clientNames.length ? `Clients: ${formatSelectedNames(clientNames)}` : "", segmentNames.length ? `Segments: ${formatSelectedNames(segmentNames)}` : ""].filter(Boolean);
  return values.join(" · ") || "No client access";
}
