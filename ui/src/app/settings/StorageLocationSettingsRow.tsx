import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { requestJson } from "../../api/client";
import "./storage-location-settings.css";

type StorageStatus = { state: string; path: string };

export function StorageLocationSettingsRow() {
  const storage = useQuery({
    queryKey: ["settings-storage-status"],
    queryFn: () => requestJson<StorageStatus>("/api/storage/status", { cache: "no-store" }),
    retry: false,
    gcTime: 0,
  });
  const [message, setMessage] = useState("");
  const [opening, setOpening] = useState(false);
  const path = !storage.isError && storage.data?.state === "ready" ? storage.data.path : "";

  useEffect(() => {
    if (message !== "Copied") return;
    const timer = window.setTimeout(() => setMessage(""), 2000);
    return () => window.clearTimeout(timer);
  }, [message]);

  async function copyPath() {
    try {
      await navigator.clipboard.writeText(path);
      setMessage("Copied");
    } catch {
      setMessage("Could not copy the storage location.");
    }
  }

  async function openFolder() {
    setOpening(true);
    setMessage("");
    try {
      await requestJson("/api/storage/open-folder", { method: "POST" });
    } catch {
      setMessage("Could not open the storage folder.");
      void storage.refetch();
    } finally {
      setOpening(false);
    }
  }

  return (
    <div className="unified-settings-group storage-location-settings">
      <div className="unified-settings-row">
        <span>
          <strong>Storage location</strong>
          <small className="storage-location-settings__path">
            {path || (storage.isPending ? "Loading storage location…" : "Storage location unavailable")}
          </small>
        </span>
        <div className="storage-location-settings__actions">
          <button type="button" className="pill-button" disabled={!path} onClick={() => void copyPath()}>Copy</button>
          <button type="button" className="pill-button" disabled={!path || opening} onClick={() => void openFolder()}>Open folder</button>
        </div>
      </div>
      <small role="status">{message}</small>
    </div>
  );
}
