import { Check } from "lucide-react";

type ViewStatus = "new" | "updated" | "seen";

export function PortalReadBadge({ read, pending = false, onToggle, viewStatus }: { read: boolean; pending?: boolean; onToggle: () => void; viewStatus?: ViewStatus }) {
  const seen = viewStatus ? viewStatus === "seen" : read;
  const action = viewStatus ? (seen ? "Mark as unseen" : "Mark as seen") : (read ? "Mark as unread" : "Mark as read");
  const label = pending ? `Updating ${viewStatus ? "view" : "read"} status. ${action} is temporarily unavailable.` : action;
  return <button
    className={seen ? "portal-read-badge portal-read-badge--read" : "portal-read-badge"}
    type="button"
    disabled={pending}
    aria-busy={pending}
    aria-label={label}
    title={label}
    onClick={(event) => { event.stopPropagation(); onToggle(); }}
  >{seen ? <><Check size={12} /> {viewStatus ? "SEEN" : "READ"}</> : viewStatus?.toUpperCase() || "UNREAD"}</button>;
}
