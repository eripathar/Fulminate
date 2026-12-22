import { useCallback, useEffect, useRef, useState } from "react";
import { requestJson } from "../../api/client";

export type RecentManualDownloadStatus = "saved" | "failed";

export type RecentManualDownload = {
  id: number;
  filename: string;
  targetPath: string;
  size: number | null;
  savedAt: string;
  status: RecentManualDownloadStatus;
  canOpen: boolean;
  error?: string;
};

type RecentApiItem = {
  id?: number;
  filename?: string;
  target_path?: string;
  size?: number | null;
  saved_at?: string;
  status?: string;
  can_open?: boolean;
  error?: string;
};

type RecentApiPayload = {
  items?: RecentApiItem[];
};

const POLL_INTERVAL_MS = 2000;

function normalize(item: RecentApiItem): RecentManualDownload | null {
  const id = typeof item.id === "number" ? item.id : Number(item.id);
  if (!Number.isFinite(id) || id <= 0) return null;
  const status = item.status === "failed" ? "failed" : "saved";
  return {
    id,
    filename: (item.filename ?? "").trim() || "download",
    targetPath: (item.target_path ?? "").trim(),
    size: typeof item.size === "number" && Number.isFinite(item.size) ? item.size : null,
    savedAt: item.saved_at ?? "",
    status,
    canOpen: item.can_open === true,
    error: item.error,
  };
}

export function useRecentManualDownloads(): {
  items: RecentManualDownload[];
  dismiss: (id: number) => void;
} {
  const [items, setItems] = useState<RecentManualDownload[]>([]);
  const sinceIdRef = useRef(0);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((entry) => entry.id !== id));
    // Fire-and-forget; backend trims its queue up to this id so subsequent
    // polls do not re-deliver the same entry on a fresh session attach.
    void requestJson("/api/manual-download/recent/ack", {
      method: "POST",
      body: JSON.stringify({ up_to_id: id }),
    }).catch(() => {
      // Transient errors are fine — entry is already gone from the UI.
    });
  }, []);

  useEffect(() => {
    let cancelled = false;

    const tick = async () => {
      if (cancelled) return;
      try {
        const data = await requestJson<RecentApiPayload>(
          `/api/manual-download/recent?since=${sinceIdRef.current}`,
        );
        const incoming = (data.items ?? [])
          .map(normalize)
          .filter((entry): entry is RecentManualDownload => entry !== null);
        if (incoming.length === 0) return;
        const maxId = incoming.reduce((acc, entry) => (entry.id > acc ? entry.id : acc), sinceIdRef.current);
        sinceIdRef.current = maxId;
        setItems((prev) => {
          const seen = new Set(prev.map((entry) => entry.id));
          const merged = [...prev];
          for (const entry of incoming) {
            if (!seen.has(entry.id)) merged.push(entry);
          }
          return merged;
        });
      } catch {
        // Sidecar may be momentarily unreachable; keep existing toasts.
      }
    };

    void tick();
    const id = window.setInterval(() => void tick(), POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  return { items, dismiss };
}
