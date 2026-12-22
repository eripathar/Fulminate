import { applicationSessionHeaders, subscribeApplicationSession } from "./appSession";
import { sidecarAuthHeaders, waitForRuntimeBaseUrl } from "./client";
import { isRemoteBrowser } from "./runtimeMode";
import { isLocalServiceShuttingDown, setLocalServiceShuttingDown } from "./localServiceRecovery";

type ChangeEvent = "changed" | "client-access";
type Listener = (event: ChangeEvent) => void;
const listeners = new Set<Listener>();
let controller: AbortController | null = null;
let unsubscribeSession: (() => void) | null = null;
const canConnect = () => !isLocalServiceShuttingDown() && (import.meta.env.MODE !== "local-browser" || Boolean(applicationSessionHeaders()["x-fulminate-user-session"]));

export function subscribeRuntimeChanges(listener: () => void, event: ChangeEvent = "changed"): () => void {
  const handleEvent: Listener = (received) => { if (received === event) listener(); };
  listeners.add(handleEvent);
  if (!unsubscribeSession) {
    unsubscribeSession = subscribeApplicationSession(() => {
      controller?.abort(); controller = null;
      queueMicrotask(() => { if (listeners.size && canConnect() && !controller) void connect(); });
    });
  }
  if (canConnect() && (!controller || controller.signal.aborted)) void connect();
  return () => { listeners.delete(handleEvent); if (!listeners.size) { controller?.abort(); unsubscribeSession?.(); unsubscribeSession = null; } };
}

async function connect(): Promise<void> {
  const active = new AbortController();
  controller = active;
  let delay = 250;
  let remoteAccessRejected = false;
  while (!active.signal.aborted && listeners.size) {
    let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
    try {
      const baseUrl = await waitForRuntimeBaseUrl();
      const response = await fetch(isRemoteBrowser() ? "/api/remote/activity/events" : `${baseUrl}/api/activity/events`, { headers: { ...sidecarAuthHeaders(), ...applicationSessionHeaders() }, signal: active.signal, cache: "no-store" });
      if (!response.ok || !response.body) {
        // The remote gateway has already rejected this browser before the
        // application can authenticate it. Retrying a permanent refusal keeps
        // invalidating the activity query while the client selector is open.
        if (isRemoteBrowser() && (response.status === 401 || response.status === 403)) {
          remoteAccessRejected = true;
          break;
        }
        throw new Error("Change stream unavailable.");
      }
      delay = 250;
      reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = "";
      while (!active.signal.aborted) {
        const next = await reader.read();
        if (next.done) break;
        pending = (pending + decoder.decode(next.value, { stream: true })).slice(-16_384);
        const blocks = pending.split("\n\n"); pending = blocks.pop() ?? "";
        if (blocks.some((block) => block.split("\n").includes("event: shutdown"))) {
          setLocalServiceShuttingDown(true, "sidecar");
          break;
        }
        for (const event of ["changed", "client-access"] as const) {
          if (blocks.some((block) => block.split("\n").includes(`event: ${event}`))) {
            listeners.forEach((item) => { try { item(event); } catch {} });
          }
        }
      }
    } catch { /* reconnect after an actual disconnect */ }
    finally {
      if (reader) {
        try { await reader.cancel(); } catch {}
        try { reader.releaseLock(); } catch {}
      }
    }
    if (!canConnect()) break;
    if (!active.signal.aborted && listeners.size) { await new Promise((resolve) => window.setTimeout(resolve, delay)); delay = Math.min(delay * 2, 5_000); }
  }
  if (controller === active) controller = null;
  if (listeners.size && !controller && !remoteAccessRejected && canConnect()) void connect();
}
