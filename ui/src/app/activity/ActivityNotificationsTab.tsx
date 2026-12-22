import type { ActivityNotification } from "./activityRecords";

function relativeTime(value: string) {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(value).getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

export function ActivityNotificationsTab({ items }: { items: ActivityNotification[]; compact?: boolean }) {
  return (
    <div className="activity-list">
      {!items.length ? <p className="activity-empty">No notifications in this session.</p> : null}
      {items.map((item) => (
        <article className={`activity-notification activity-notification--${item.severity}${item.read ? "" : " activity-notification--unread"}`} key={item.notification_id}>
          <header><strong>{item.title}</strong><time title={new Date(item.created_at).toLocaleString()}>{relativeTime(item.created_at)}</time></header>
          <p>{item.message}</p>
          <span>{item.source_label || (item.client_scope === "other_client" ? "Another client" : item.client_scope === "global" ? "Global" : "Current client")}</span>
        </article>
      ))}
    </div>
  );
}
