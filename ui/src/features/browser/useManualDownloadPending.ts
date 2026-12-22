import { useEffect, useState } from "react";
import { requestJson } from "../../api/client";

export type PendingManualDownload = {
  filename: string;
  url: string;
  capturedAt: string;
  size: number | null;
};

type PendingApiPayload = {
  pending?: boolean;
  filename?: string;
  url?: string;
  captured_at?: string;
  size?: number | null;
};

const POLL_INTERVAL_MS = 2000;

export function useManualDownloadPending(): {
  pending: PendingManualDownload | null;
  refresh: () => Promise<void>;
} {
  const [pending, setPending] = useState<PendingManualDownload | null>(null);

  const fetchOnce = async () => {
    try {
      const data = await requestJson<PendingApiPayload>("/api/manual-download/pending");
      const filename = (data.filename ?? "").trim();
      if (!data.pending && !filename) {
        setPending(null);
        return;
      }
      setPending({
        filename: filename || "download",
        url: data.url ?? "",
        capturedAt: data.captured_at ?? "",
        size: typeof data.size === "number" && Number.isFinite(data.size) ? data.size : null,
      });
    } catch {
      // Keep the existing modal visible during transient sidecar errors.
    }
  };

  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      if (cancelled) return;
      await fetchOnce();
    };
    void tick();
    const id = window.setInterval(() => void tick(), POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  return { pending, refresh: fetchOnce };
}
