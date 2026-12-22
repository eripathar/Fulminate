/** Pure helpers for feed notices: which announcements to show and which were dismissed. */
export const MAX_VISIBLE_ANNOUNCEMENTS = 3;
export const MAX_REMEMBERED_DISMISSALS = 200;
export const DISMISSED_STORAGE_KEY = "fulminate.dismissedAnnouncements";

export type FeedAnnouncement = { id: string; title: string; message: string };
export type KeyValueStore = { getItem(key: string): string | null; setItem(key: string, value: string): void };

export function readDismissedIds(store: KeyValueStore): string[] {
  try {
    const value: unknown = JSON.parse(store.getItem(DISMISSED_STORAGE_KEY) || "[]");
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

export function rememberDismissed(store: KeyValueStore, id: string): void {
  try {
    const ids = readDismissedIds(store).filter((item) => item !== id);
    store.setItem(DISMISSED_STORAGE_KEY, JSON.stringify([...ids, id].slice(-MAX_REMEMBERED_DISMISSALS)));
  } catch {
    // Storage can be unavailable; the announcement then shows again next launch.
  }
}

/** Feed order decides priority; dismissed IDs never show again. */
export function announcementsToShow(items: FeedAnnouncement[], dismissedIds: string[]): FeedAnnouncement[] {
  const dismissed = new Set(dismissedIds);
  return items.filter((item) => !dismissed.has(item.id)).slice(0, MAX_VISIBLE_ANNOUNCEMENTS);
}

export function announcementText(item: FeedAnnouncement): string {
  return `${item.title} - ${item.message}`;
}
